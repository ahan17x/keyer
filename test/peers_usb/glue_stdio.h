/* Forced include for TinyUSB's examples/host/cdc_msc_hid/src/hid_app.c only
 * (test/peers_usb.mk): its printf, putchar and fflush go to the glue's log,
 * which test/test_peers_usb.py reads with the simulation time. Ours. */
#ifndef PEERS_USB_GLUE_STDIO_H
#define PEERS_USB_GLUE_STDIO_H
#include <stdio.h>
int glue_printf(const char *fmt, ...);
int glue_putchar(int c);
#define printf glue_printf
#define putchar glue_putchar
#define fflush(f) ((void) (f))
#endif
