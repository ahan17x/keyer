# A stand-in for the Tiny Tapeout demo board SDK's DemoBoard
# (TinyTapeout/tt-micropython-firmware, src/ttboard/demoboard.py at
# f2e54ebe45, docs/FACTS.md T41), for tools/dayone/run.py: only the calls
# tools/keyerhost.py's BoardTransport makes, sent over _link to the chip
# model instead of to the board.
#
# Selecting a project follows the SDK's DemoBoard.apply_user_config() for a
# project with no config.ini section (T42): the project clock is stopped,
# the reset is pulsed for 2 ms the first time the project is selected (with
# no clock running, so a synchronous reset does not take), and the clock is
# started at the shuttle's clock_hz for the project (info.yaml: 60 MHz).
# The SDK's log lines are not imitated.
#
# SPDX-License-Identifier: Apache-2.0

import _link
import time

PROJECT_CLOCK_HZ = {"tt_um_ahan17x_keyer": 60000000}     # info.yaml clock_hz


class Design:
    def __init__(self, board, name):
        self._board, self.name = board, name
        self.clock_hz = PROJECT_CLOCK_HZ[name]

    def enable(self):
        b = bytes(self.name, "utf-8")
        if _link.ask(bytes([_link.OP_ENABLE, len(b)]) + b, 1)[0]:
            raise RuntimeError("the emulated shuttle has no project %s" % self.name)
        self._board.shuttle.enabled = self
        self._board._apply_user_config(self)

    def __repr__(self):
        return "<Design %s>" % self.name


class ProjectMux:
    def __init__(self, board):
        self._board = board
        self.enabled = None
        self._designs = {}

    def __getattr__(self, name):
        if name.startswith("_") or name not in PROJECT_CLOCK_HZ:
            raise AttributeError(name)
        d = self._designs.get(name)
        if d is None:
            d = self._designs[name] = Design(self._board, name)
        return d


class DemoBoard:
    _DemoBoardSingleton_Instance = None

    @classmethod
    def get(cls):
        if cls._DemoBoardSingleton_Instance is None:
            cls._DemoBoardSingleton_Instance = cls()
        return cls._DemoBoardSingleton_Instance

    def __init__(self):
        self.shuttle = ProjectMux(self)
        self._clock_hz = 0
        self._loaded = {}

    def reset_project(self, putInReset):
        _link.send(bytes([_link.OP_RESET, 1 if putInReset else 0]))

    def clock_project_PWM(self, freqHz, duty_u16=0x7FFF, quiet=False, max_rp2040_freq=0):
        self._clock_hz = int(freqHz)
        _link.send(bytes([_link.OP_CLOCK]) + _link.u32(self._clock_hz))

    def clock_project_stop(self):
        self.clock_project_PWM(0)

    @property
    def is_auto_clocking(self):
        return self._clock_hz > 0

    @property
    def auto_clocking_freq(self):
        return self._clock_hz

    def _apply_user_config(self, design):
        self.clock_project_stop()
        if design.name not in self._loaded:
            self._loaded[design.name] = True
            self.reset_project(True)
            time.sleep_ms(2)
            self.reset_project(False)
        if design.clock_hz:
            self.clock_project_PWM(design.clock_hz)
