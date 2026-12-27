/* Host controller driver (TinyUSB's hcd_* API, src/host/hcd.h) for the
 * outside-host harness, test/test_peers_usb.py. OURS: this file is the glue
 * between two outside projects, TinyUSB 0.21.0's host stack (which calls
 * these functions and does the enumeration) and OpenCores usbhostslave 2.2's
 * usbHost (whose registers test_peers_usb.py drives, one transaction each).
 *
 * What this file decides, and so what is ours, not TinyUSB's or
 * usbhostslave's:
 *   - splitting a TinyUSB transfer into transactions of the endpoint's max
 *     packet size, and when a transfer is complete (a short packet, or the
 *     requested length);
 *   - the DATA0/DATA1 toggle (SETUP sets 1 on EP0; a zero-length transfer
 *     on EP0 is the status stage, always DATA1; each ACKed packet flips);
 *     an IN packet with the wrong toggle is dropped and the IN repeated;
 *   - retrying a NAKed transaction (test_peers_usb.py waits between tries);
 *   - mapping the transaction's outcome to TinyUSB's result: STALL to
 *     XFER_RESULT_STALLED; a CRC or bit-stuff error, a time-out, an
 *     overflow or a packet longer than asked to XFER_RESULT_FAILED. A real
 *     controller may retry a failed transaction in hardware first
 *     (unverified: no host controller specification was fetched; facts.md
 *     PU.32); this one does not, and TinyUSB's usbh.c retries the whole
 *     control transfer itself (USBH_CONTROL_RETRY_MAX = 3).
 *   - the host's millisecond clock (tusb_time_millis_api): virtual, advanced
 *     by test_peers_usb.py while the host waits, so that TinyUSB's waits
 *     (150 ms debounce, 50 ms reset, 10 ms recovery, 2 ms after SET_ADDRESS)
 *     pass in less simulated time (test_peers_usb.py IDLE_US_PER_MS).
 *
 * The callbacks at the end record what TinyUSB reports (device descriptor,
 * configuration descriptor, HID mount, reports) for the test to read, then
 * call the TinyUSB example application (hid_app.c, its callbacks renamed
 * app_* by test/peers_usb.mk).
 */
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "tusb.h"
#include "host/hcd.h"
#include "host/usbh.h"

/* ------------------------------------------------------------------ log */

#define LOG_CAP 262144
static char g_log[LOG_CAP];
static int g_loglen;

int glue_printf(const char *fmt, ...) {
  va_list ap;
  int room = LOG_CAP - 1 - g_loglen;
  int n = 0;
  if (room <= 1) return 0;
  va_start(ap, fmt);
  n = vsnprintf(g_log + g_loglen, (size_t) room, fmt, ap);
  va_end(ap);
  if (n < 0) return n;
  if (n > room - 1) n = room - 1;
  g_loglen += n;
  return n;
}

int glue_putchar(int c) {
  if (g_loglen < LOG_CAP - 1) g_log[g_loglen++] = (char) c;
  return c;
}

int glue_log_read(char *out, int cap) {
  int n = g_loglen < cap ? g_loglen : cap;
  memcpy(out, g_log, (size_t) n);
  memmove(g_log, g_log + n, (size_t) (g_loglen - n));
  g_loglen -= n;
  return n;
}

/* ------------------------------------------------------------ host time */

static uint32_t g_ms;
uint32_t tusb_time_millis_api(void) { return g_ms; }
void tusb_time_delay_ms_api(uint32_t ms) { g_ms += ms; }
void glue_advance_ms(uint32_t ms) { g_ms += ms; }
uint32_t glue_ms(void) { return g_ms; }

/* ----------------------------------------------------------------- port */

static int g_connected;
static int g_speed = TUSB_SPEED_LOW;

void glue_set_port(int connected, int speed) {
  g_connected = connected;
  g_speed = speed;
}
void glue_attach(void) { hcd_event_device_attach(0, false); }
void glue_detach(void) { hcd_event_device_remove(0, false); }

enum { OP_NONE = 0, OP_RESET_START = 1, OP_RESET_END = 2, OP_XACT = 3 };
#define NOPS 8
static int g_ops[NOPS];
static int g_nops;
static void push_op(int op) { if (g_nops < NOPS) g_ops[g_nops++] = op; }

/* ------------------------------------------------------------ endpoints */

typedef struct {
  bool used, active, setup;
  uint8_t daddr, epnum, dir, type;   /* dir of the current transfer: 0 out, 1 in */
  uint16_t mps;
  uint8_t toggle;
  uint8_t *buf;
  uint16_t len, done;
  uint8_t setup_pkt[8];
} ep_t;

#define NEP 16
static ep_t g_ep[NEP];
static int g_rr;          /* round-robin start */
static int g_cur = -1;    /* endpoint of the transaction handed out */

static ep_t *ep_find(uint8_t daddr, uint8_t epnum, uint8_t dir) {
  for (int i = 0; i < NEP; i++) {
    ep_t *e = &g_ep[i];
    if (e->used && e->daddr == daddr && e->epnum == epnum && (epnum == 0 || e->dir == dir)) return e;
  }
  return NULL;
}

/* The transaction handed to the test: kind 0 SETUP, 1 IN, 2 OUT. */
static struct {
  int kind, daddr, epnum, toggle, len, type, mps;
  uint8_t data[64];
} g_x;

int glue_x(int field) {
  switch (field) {
    case 0: return g_x.kind;
    case 1: return g_x.daddr;
    case 2: return g_x.epnum;
    case 3: return g_x.toggle;
    case 4: return g_x.len;
    case 5: return g_x.type;
    case 6: return g_x.mps;
    default: return -1;
  }
}
uint8_t *glue_x_data(void) { return g_x.data; }

int glue_next(void) {
  if (g_nops) {
    int op = g_ops[0];
    memmove(g_ops, g_ops + 1, sizeof(int) * (size_t) (--g_nops));
    return op;
  }
  for (int k = 0; k < NEP; k++) {
    int i = (g_rr + k) % NEP;
    ep_t *e = &g_ep[i];
    if (!e->used || !e->active) continue;
    g_cur = i;
    g_rr = (i + 1) % NEP;
    g_x.daddr = e->daddr;
    g_x.epnum = e->epnum;
    g_x.type = e->type;
    g_x.mps = e->mps;
    if (e->setup) {
      g_x.kind = 0;
      g_x.toggle = 0;
      g_x.len = 8;
      memcpy(g_x.data, e->setup_pkt, 8);
    } else if (e->dir) {
      g_x.kind = 1;
      g_x.toggle = e->toggle;
      g_x.len = e->mps;
    } else {
      int n = e->len - e->done;
      if (n > e->mps) n = e->mps;
      g_x.kind = 2;
      g_x.toggle = e->toggle;
      g_x.len = n;
      if (n) memcpy(g_x.data, e->buf + e->done, (size_t) n);
    }
    return OP_XACT;
  }
  return OP_NONE;
}

static void complete(ep_t *e, xfer_result_t r) {
  uint8_t ep_addr = (uint8_t) (e->epnum | (e->dir ? 0x80 : 0));
  uint32_t n = e->setup ? 8 : e->done;
  e->active = false;
  e->setup = false;
  hcd_event_xfer_complete(e->daddr, ep_addr, n, r, false);
}

/* Outcome of the transaction from glue_next(): 0 ACK (or, for IN, a good
 * data packet, rx_len bytes in rx, rx_toggle its PID), 1 NAK, 2 STALL,
 * 3 error. Returns a code for the test's log: 0 accepted, 1 retry, 2 toggle
 * mismatch (dropped), 3 overflow. */
int glue_done(int result, int rx_len, const uint8_t *rx, int rx_toggle) {
  if (g_cur < 0) return -1;
  ep_t *e = &g_ep[g_cur];
  g_cur = -1;
  if (!e->active) return -1;
  if (result == 1) return 1;
  if (result == 2) { complete(e, XFER_RESULT_STALLED); return 0; }
  if (result == 3) { complete(e, XFER_RESULT_FAILED); return 0; }
  if (e->setup) {
    e->toggle = 1;
    complete(e, XFER_RESULT_SUCCESS);
    return 0;
  }
  if (e->dir) {
    if (rx_toggle != e->toggle) return 2;
    if (rx_len > e->mps || rx_len > e->len - e->done) {
      complete(e, XFER_RESULT_FAILED);
      return 3;
    }
    if (rx_len && e->buf) memcpy(e->buf + e->done, rx, (size_t) rx_len);
    e->done = (uint16_t) (e->done + rx_len);
    e->toggle ^= 1;
    if (rx_len < e->mps || e->done == e->len) complete(e, XFER_RESULT_SUCCESS);
    return 0;
  }
  {
    int n = e->len - e->done;
    if (n > e->mps) n = e->mps;
    e->done = (uint16_t) (e->done + n);
    e->toggle ^= 1;
    if (e->done == e->len) complete(e, XFER_RESULT_SUCCESS);
    return 0;
  }
}

/* ------------------------------------------------------ TinyUSB hcd API */

bool hcd_init(uint8_t rhport, const tusb_rhport_init_t *rh_init) {
  (void) rhport; (void) rh_init;
  return true;
}
void hcd_int_handler(uint8_t rhport, bool in_isr) { (void) rhport; (void) in_isr; }
void hcd_int_enable(uint8_t rhport) { (void) rhport; }
void hcd_int_disable(uint8_t rhport) { (void) rhport; }
uint32_t hcd_frame_number(uint8_t rhport) { (void) rhport; return g_ms; }
bool hcd_port_connect_status(uint8_t rhport) { (void) rhport; return g_connected != 0; }
void hcd_port_reset(uint8_t rhport) { (void) rhport; push_op(OP_RESET_START); }
void hcd_port_reset_end(uint8_t rhport) { (void) rhport; push_op(OP_RESET_END); }
tusb_speed_t hcd_port_speed_get(uint8_t rhport) { (void) rhport; return (tusb_speed_t) g_speed; }

void hcd_device_close(uint8_t rhport, uint8_t dev_addr) {
  (void) rhport;
  for (int i = 0; i < NEP; i++)
    if (g_ep[i].used && g_ep[i].daddr == dev_addr) memset(&g_ep[i], 0, sizeof(ep_t));
}

bool hcd_edpt_open(uint8_t rhport, uint8_t daddr, tusb_desc_endpoint_t const *ep_desc) {
  (void) rhport;
  uint8_t epnum = tu_edpt_number(ep_desc->bEndpointAddress);
  uint8_t dir = tu_edpt_dir(ep_desc->bEndpointAddress);
  ep_t *e = ep_find(daddr, epnum, dir);
  if (!e) {
    for (int i = 0; i < NEP && !e; i++)
      if (!g_ep[i].used) e = &g_ep[i];
    if (!e) return false;
    memset(e, 0, sizeof(*e));
    e->used = true;
    e->daddr = daddr;
    e->epnum = epnum;
    e->dir = dir;
  }
  e->type = ep_desc->bmAttributes.xfer;
  e->mps = tu_edpt_packet_size(ep_desc);
  if (epnum != 0) e->toggle = 0;
  return true;
}

bool hcd_edpt_close(uint8_t rhport, uint8_t daddr, uint8_t ep_addr) {
  (void) rhport;
  ep_t *e = ep_find(daddr, tu_edpt_number(ep_addr), tu_edpt_dir(ep_addr));
  if (e) memset(e, 0, sizeof(*e));
  return true;
}

bool hcd_edpt_xfer(uint8_t rhport, uint8_t daddr, uint8_t ep_addr, uint8_t *buffer, uint16_t buflen) {
  (void) rhport;
  uint8_t epnum = tu_edpt_number(ep_addr);
  ep_t *e = ep_find(daddr, epnum, tu_edpt_dir(ep_addr));
  if (!e || e->active) return false;
  e->dir = tu_edpt_dir(ep_addr);
  e->buf = buffer;
  e->len = buflen;
  e->done = 0;
  e->setup = false;
  if (epnum == 0 && buflen == 0) e->toggle = 1;     /* status stage */
  e->active = true;
  return true;
}

bool hcd_edpt_abort_xfer(uint8_t rhport, uint8_t daddr, uint8_t ep_addr) {
  (void) rhport;
  ep_t *e = ep_find(daddr, tu_edpt_number(ep_addr), tu_edpt_dir(ep_addr));
  if (e) e->active = false;
  return true;
}

bool hcd_setup_send(uint8_t rhport, uint8_t daddr, uint8_t const setup_packet[8]) {
  (void) rhport;
  ep_t *e = ep_find(daddr, 0, 0);
  if (!e) return false;
  memcpy(e->setup_pkt, setup_packet, 8);
  e->setup = true;
  e->dir = 0;
  e->done = 0;
  e->active = true;
  return true;
}

bool hcd_edpt_clear_stall(uint8_t rhport, uint8_t daddr, uint8_t ep_addr) {
  (void) rhport;
  ep_t *e = ep_find(daddr, tu_edpt_number(ep_addr), tu_edpt_dir(ep_addr));
  if (e) e->toggle = 0;
  return true;
}

/* ------------------------------------------------------------ the stack */

void glue_init(void) {
  tusb_rhport_init_t host_init = {.role = TUSB_ROLE_HOST, .speed = TUSB_SPEED_AUTO};
  tusb_init(0, &host_init);
}
void glue_task(void) { tuh_task_ext(0, false); }

/* ---------------------------------------------- what TinyUSB reports back */

static uint8_t g_devdesc[18];
static int g_devdesc_n;
static uint8_t g_cfgdesc[CFG_TUH_ENUMERATION_BUFSIZE];
static int g_cfgdesc_n;
static uint8_t g_repdesc[CFG_TUH_ENUMERATION_BUFSIZE];
static int g_repdesc_n;
static int g_mounted, g_hid_mounted, g_hid_protocol, g_nreports;
static uint8_t g_report[16];
static int g_report_n;

int glue_get(int what) {
  switch (what) {
    case 0: return g_mounted;
    case 1: return g_hid_mounted;
    case 2: return g_nreports;
    case 3: return g_devdesc_n;
    case 4: return g_cfgdesc_n;
    case 5: return g_repdesc_n;
    case 6: return g_report_n;
    case 7: return g_hid_protocol;
    default: return -1;
  }
}
uint8_t *glue_buf(int which) {
  switch (which) {
    case 0: return g_devdesc;
    case 1: return g_cfgdesc;
    case 2: return g_repdesc;
    case 3: return g_report;
    default: return NULL;
  }
}

void tuh_enum_descriptor_device_cb(uint8_t daddr, const tusb_desc_device_t *d) {
  memcpy(g_devdesc, d, 18);
  g_devdesc_n = 18;
  glue_printf("GLUE device descriptor (TinyUSB's tusb_desc_device_t) addr %u: bLength %u bDescriptorType %u "
              "bcdUSB %04x class %u/%u/%u bMaxPacketSize0 %u idVendor %04x idProduct %04x bcdDevice %04x "
              "iManufacturer %u iProduct %u iSerialNumber %u bNumConfigurations %u\n",
              daddr, d->bLength, d->bDescriptorType, d->bcdUSB, d->bDeviceClass, d->bDeviceSubClass,
              d->bDeviceProtocol, d->bMaxPacketSize0, d->idVendor, d->idProduct, d->bcdDevice,
              d->iManufacturer, d->iProduct, d->iSerialNumber, d->bNumConfigurations);
}

bool tuh_enum_descriptor_configuration_cb(uint8_t daddr, uint8_t cfg_index, const tusb_desc_configuration_t *c) {
  uint16_t total = tu_le16toh(c->wTotalLength);
  int n = total < sizeof(g_cfgdesc) ? total : (int) sizeof(g_cfgdesc);
  memcpy(g_cfgdesc, c, (size_t) n);
  g_cfgdesc_n = n;
  glue_printf("GLUE configuration %u descriptor addr %u: wTotalLength %u bNumInterfaces %u "
              "bConfigurationValue %u bmAttributes %02x bMaxPower %u\n",
              cfg_index, daddr, total, c->bNumInterfaces, c->bConfigurationValue, c->bmAttributes,
              c->bMaxPower);
  /* walk it with TinyUSB's descriptor helpers */
  uint8_t const *p = (uint8_t const *) c;
  uint8_t const *end = p + n;
  while (p < end && tu_desc_len(p) != 0) {
    glue_printf("GLUE   descriptor type %02x length %u:", tu_desc_type(p), tu_desc_len(p));
    for (int i = 0; i < tu_desc_len(p) && p + i < end; i++) glue_printf(" %02x", p[i]);
    glue_printf("\n");
    p = tu_desc_next(p);
  }
  return true;
}

void tuh_mount_cb(uint8_t daddr) {
  g_mounted = daddr;
  glue_printf("GLUE tuh_mount_cb: device %u mounted\n", daddr);
}

void tuh_umount_cb(uint8_t daddr) {
  glue_printf("GLUE tuh_umount_cb: device %u unmounted\n", daddr);
}

void app_hid_mount_cb(uint8_t dev_addr, uint8_t instance, uint8_t const *desc_report, uint16_t desc_len);
void app_hid_umount_cb(uint8_t dev_addr, uint8_t instance);
void app_hid_report_received_cb(uint8_t dev_addr, uint8_t instance, uint8_t const *report, uint16_t len);

void tuh_hid_mount_cb(uint8_t dev_addr, uint8_t instance, uint8_t const *desc_report, uint16_t desc_len) {
  tuh_hid_report_info_t info[4];
  int n = desc_len < sizeof(g_repdesc) ? desc_len : (int) sizeof(g_repdesc);
  if (desc_report && n) memcpy(g_repdesc, desc_report, (size_t) n);
  g_repdesc_n = desc_report ? n : 0;
  g_hid_mounted = 1;
  g_hid_protocol = tuh_hid_interface_protocol(dev_addr, instance);
  uint8_t k = desc_report ? tuh_hid_parse_report_descriptor(info, 4, desc_report, desc_len) : 0;
  glue_printf("GLUE HID report descriptor: %u bytes; tuh_hid_parse_report_descriptor finds %u report(s)", desc_len, k);
  for (uint8_t i = 0; i < k; i++)
    glue_printf(" [id %u usage_page %u usage %u]", info[i].report_id, info[i].usage_page, info[i].usage);
  glue_printf("; interface protocol %u, protocol mode %u\n", g_hid_protocol,
              tuh_hid_get_protocol(dev_addr, instance));
  app_hid_mount_cb(dev_addr, instance, desc_report, desc_len);
}

void tuh_hid_umount_cb(uint8_t dev_addr, uint8_t instance) {
  app_hid_umount_cb(dev_addr, instance);
}

void tuh_hid_report_received_cb(uint8_t dev_addr, uint8_t instance, uint8_t const *report, uint16_t len) {
  int n = len < sizeof(g_report) ? len : (int) sizeof(g_report);
  memcpy(g_report, report, (size_t) n);
  g_report_n = n;
  g_nreports++;
  glue_printf("GLUE HID report %d from device %u:", g_nreports, dev_addr);
  for (int i = 0; i < n; i++) glue_printf(" %02x", report[i]);
  glue_printf("\nGLUE hid_app.c prints: ");
  app_hid_report_received_cb(dev_addr, instance, report, len);
  glue_printf("\n");
}
