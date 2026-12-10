"""A DS1104Z-Plus SCPI mock for tests without hardware.

It implements the subset of the official command set used by the driver,
including chunked :WAV:DATA? blocks, screenshot/setup binary blocks, and
optional response fragmentation or a one-shot truncated waveform block.
"""

from __future__ import annotations

import base64
import math
import socket
import struct
import sys
import threading
import time
from typing import ClassVar, Self

PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


class MockCommandError(ValueError):
    """Unknown SCPI command in strict mock mode."""


class MockScope:
    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 15555,
        points: int = 300_000,
        *,
        fragment_size: int = 0,
        truncate_waveform_once: bool = False,
        response_delay: float = 0.0,
        strict: bool = True,
    ):
        self.host = host
        self.port = int(port)
        self.points = int(points)
        self.fragment_size = int(fragment_size)
        self.truncate_waveform_once = truncate_waveform_once
        self.response_delay = float(response_delay)
        self.strict = bool(strict)
        self.commands: list[str] = []
        self.unknown_commands: list[str] = []
        self._truncated_done = False

        self.sample_rate = 1_000_000.0
        self.x_increment = 1.0 / self.sample_rate
        self.x_origin = -0.0003
        self.x_reference = 0.0
        self.y_increment = 0.01
        self.y_origin = -10.0
        self.y_reference = 128.0

        self.trigger_state = "STOP"
        self.wav_source = "CHAN1"
        self.wav_mode = "RAW"
        self.wav_format = "BYTE"
        self.wav_start = 1
        self.wav_stop = self.points

        self.timebase = {
            "MODE": "MAIN",
            "SCAL": 0.001,
            "OFFS": 0.0,
            "DEL_ENAB": "0",
            "DEL_SCAL": 0.0000005,
            "DEL_OFFS": 0.0,
        }
        self.acq = {"TYPE": "NORM", "AVER": "2", "MDEP": "AUTO", "SRAT": self.sample_rate}
        self.channels = {
            ch: {
                "DISP": "1" if ch == 1 else "0",
                "SCAL": 1.0,
                "RANG": 8.0,
                "OFFS": 0.0,
                "COUP": "DC",
                "PROB": 10.0,
                "BWL": "OFF",
                "INV": "0",
                "UNIT": "VOLT",
                "VERN": "0",
            }
            for ch in range(1, 5)
        }
        self.trigger = {
            "MODE": "EDGE",
            "SWEEP": "AUTO",
            "COUP": "DC",
            "HOLD": 16e-9,
            "NREJ": "0",
            "POS": "100",
        }
        self.edge = {"SOUR": "CHAN1", "SLOP": "POS", "LEV": 0.0}
        self.pulse = {
            "SOUR": "CHAN1",
            "WHEN": "PGR",
            "WIDT": 1e-6,
            "UWID": 2e-6,
            "LWID": 1e-6,
            "LEV": 0.0,
        }
        self.slope = {
            "SOUR": "CHAN1",
            "WHEN": "PGR",
            "TIME": 1e-6,
            "TUPP": 2e-6,
            "TLOW": 1e-6,
            "WIND": "TA",
            "ALEV": 0.1,
            "BLEV": -0.1,
        }
        self.video = {
            "SOUR": "CHAN1",
            "POL": "POS",
            "MODE": "ALIN",
            "LINE": 1,
            "STAN": "NTSC",
            "LEV": 0.0,
        }
        self.meas = {
            "SOUR": "CHAN1",
            "ADIS": "0",
            "AMSOUR": "CHAN1",
            "STAT_DIS": "0",
            "STAT_MODE": "EXTR",
            "SET_MAX": 90,
            "SET_MID": 50,
            "SET_MIN": 10,
            "DSA": "CHAN1",
            "DSB": "CHAN2",
            "PSA": "CHAN1",
            "PSB": "CHAN2",
            "COUN_SOUR": "OFF",
            "COUN_VAL": 1_000_000.0,
        }
        self.math = {
            "DISP": "0",
            "OPER": "ADD",
            "SOUR1": "CHAN1",
            "SOUR2": "CHAN1",
            "LSOUR1": "CHAN1",
            "LSOUR2": "CHAN2",
            "SCAL": 1.0,
            "OFFS": 0.0,
            "INV": "0",
            "FFT_SOUR": "CHAN1",
            "FFT_WIND": "RECT",
            "FFT_SPL": "1",
            "FFT_UNIT": "DB",
            "FFT_HSC": 5_000_000.0,
            "FFT_HCEN": 5_000_000.0,
            "FFT_MODE": "TRAC",
        }
        self.display = {
            "TYPE": "VECT",
            "GRID": "FULL",
            "PERS": "MIN",
            "WBR": 60,
            "GBR": 50,
        }
        self.cursor = {
            "MODE": "OFF",
            "TYPE": "X",
            "SOUR": "CHAN1",
            "TUNIT": "S",
            "VUNIT": "SOUR",
            "AX": 100,
            "BX": 500,
            "AY": 100,
            "BY": 300,
        }
        self.la = {
            "STAT": "0",
            "SIZE": "SMAL",
            "ACT": "NONE",
            "AUTOSORT": "1",
            "TCAL": 0.0,
            "POD1_DISP": "0",
            "POD2_DISP": "0",
            "POD1_THR": 1.4,
            "POD2_THR": 1.4,
            "DIG_DISP": {n: "1" if n < 8 else "0" for n in range(16)},
            "DIG_LABEL": {n: "No Label" for n in range(16)},
            "DIG_POS": {n: n for n in range(16)},
        }
        self.registers: dict[str, str] = {}
        self.setup_payload = b"MOCK-SETUP-" + bytes(range(64))

        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> MockScope:
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind((self.host, self.port))
        self._server.listen(5)
        self._server.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, name="mock-scope", daemon=True)
        self._thread.start()
        time.sleep(0.1)
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2)

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(self, *exc_info: object) -> None:
        self.stop()

    # -- server ------------------------------------------------------------

    def _serve(self) -> None:
        assert self._server is not None
        while not self._stop.is_set():
            try:
                conn, _addr = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _send(self, conn: socket.socket, payload: bytes) -> None:
        if self.fragment_size <= 0:
            conn.sendall(payload)
            return
        for offset in range(0, len(payload), self.fragment_size):
            conn.sendall(payload[offset : offset + self.fragment_size])
            time.sleep(0.001)

    def _handle(self, conn: socket.socket) -> None:
        conn.settimeout(5.0)
        buf = bytearray()
        try:
            while not self._stop.is_set():
                data = conn.recv(4096)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    pos = buf.find(b"\n")
                    line = bytes(buf[:pos]).decode("ascii", "replace").strip()
                    del buf[: pos + 1]
                    if not line:
                        continue
                    response = self._process(line)
                    if response is not None:
                        if self.response_delay:
                            time.sleep(self.response_delay)
                        self._send(conn, response)
        except MockCommandError as exc:
            print(f"[mock] unknown SCPI: {exc}", file=sys.stderr)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    # -- waveform data -----------------------------------------------------

    def _effective_points(self) -> int:
        return 1200 if self.wav_mode == "NORM" else self.points

    def _is_digital_source(self) -> bool:
        return self.wav_source.upper().startswith("D")

    def _preamble(self) -> bytes:
        if self._is_digital_source():
            # Reproduce the 00.04.05.SP2 firmware quirk: RAW digital preamble
            # reports a bogus XINCREMENT (5 us) regardless of the real rate.
            text = ",".join(
                [
                    "0",
                    "2",
                    str(self._effective_points()),
                    "1",
                    "5.000000e-06",
                    f"{self.x_origin:.12g}",
                    f"{self.x_reference:.12g}",
                    "0",
                    "0",
                    "0",
                ]
            )
            return (text + "\n").encode("ascii")
        fmt_code = {"BYTE": 0, "WORD": 1, "ASC": 2}.get(self.wav_format, 0)
        type_code = {"NORM": 0, "MAX": 1, "RAW": 2}.get(self.wav_mode, 2)
        text = ",".join(
            [
                str(fmt_code),
                str(type_code),
                str(self._effective_points()),
                "1",
                f"{self.x_increment:.12g}",
                f"{self.x_origin:.12g}",
                f"{self.x_reference:.12g}",
                f"{self.y_increment:.12g}",
                f"{self.y_origin:.12g}",
                f"{self.y_reference:.12g}",
            ]
        )
        return (text + "\n").encode("ascii")

    def _sample_code(self, index_zero_based: int) -> int:
        value = 128 + round(100.0 * math.sin(2.0 * math.pi * index_zero_based / 1000.0))
        return max(0, min(255, value))

    def _digital_byte(self, index_zero_based: int) -> int:
        # D0: 1 kHz-equivalent at 1 MSa/s (500 samples high / 500 low),
        # slower for the upper bits so each channel has distinct edges.
        value = 0
        for offset in range(8):
            half_period = 500 * (1 << offset)
            if (index_zero_based // half_period) % 2:
                value |= 1 << offset
        return value

    def _waveform_data(self) -> bytes:
        total = self._effective_points()
        start = max(1, int(self.wav_start))
        stop = min(total, int(self.wav_stop))
        count = max(0, stop - start + 1)

        if self._is_digital_source():
            payload = bytes(
                self._digital_byte(i) for i in range(start - 1, start - 1 + count)
            )
            header = f"#9{len(payload):09d}".encode("ascii")
            return header + payload + b"\n"

        codes = [self._sample_code(i) for i in range(start - 1, start - 1 + count)]

        if self.wav_format == "ASC":
            text = ",".join(
                f"{(code - self.y_origin - self.y_reference) * self.y_increment:.9g}"
                for code in codes
            )
            return (text + "\n").encode("ascii")

        if self.wav_format == "WORD":
            payload = struct.pack("<" + "H" * count, *codes)
        else:
            payload = bytes(codes)

        if self.truncate_waveform_once and not self._truncated_done and payload:
            self._truncated_done = True
            payload = payload[:-1]

        header = f"#9{len(payload):09d}".encode("ascii")
        return header + payload + b"\n"

    # -- SCPI --------------------------------------------------------------

    _COMPONENT_ALIASES: ClassVar[dict[str, str]] = {
        "PREAMBLE": "PRE",
        "SOURCE": "SOUR",
        "SOURCE1": "SOUR1",
        "SOURCE2": "SOUR2",
        "LSOURCE1": "LSOUR1",
        "LSOURCE2": "LSOUR2",
        "FORMAT": "FORM",
        "START": "STAR",
        "SCALE": "SCAL",
        "RANGE": "RANG",
        "OFFSET": "OFFS",
        "COUPLING": "COUP",
        "PROBE": "PROB",
        "BWLIMIT": "BWL",
        "INVERT": "INV",
        "UNITS": "UNIT",
        "VERNIER": "VERN",
        "STATUS": "STAT",
        "SWEEP": "SWE",
        "HOLDOFF": "HOLD",
        "NREJECT": "NREJ",
        "POSITION": "POS",
        "SLOPE": "SLOP",
        "LEVEL": "LEV",
        "WIDTH": "WIDT",
        "UWIDTH": "UWID",
        "LWIDTH": "LWID",
        "ENABLE": "ENAB",
        "DELAY": "DEL",
        "PULSE": "PULS",
        "VIDEO": "VID",
        "POLARITY": "POL",
        "STANDARD": "STAN",
        "ACQUIRE": "ACQ",
        "AVERAGES": "AVER",
        "MDEPTH": "MDEP",
        "SRATE": "SRAT",
        "MEASURE": "MEAS",
        "ADISPLAY": "ADIS",
        "AMSOURCE": "AMSOUR",
        "STATISTIC": "STAT",
        "DISPLAY": "DISP",
        "COUNTER": "COUN",
        "VALUE": "VAL",
        "OPERATOR": "OPER",
        "WINDOW": "WIND",
        "SPLIT": "SPL",
        "HSCALE": "HSC",
        "HCENTER": "HCEN",
        "GRADING": "GRAD",
        "WBRIGHTNESS": "WBR",
        "GBRIGHTNESS": "GBR",
        "CURSOR": "CURS",
        "MANUAL": "MAN",
        "TRACK": "TRAC",
        "TUNIT": "TUN",
        "VUNIT": "VUN",
        "SYSTEM": "SYST",
        "STATE": "STAT",
        "ACTIVE": "ACT",
        "THRESHOLD": "THR",
        "TRIGGER": "TRIG",
        "WAVEFORM": "WAV",
        "ERROR": "ERR",
    }

    @classmethod
    def _canonical(cls, head: str) -> str:
        components = [cls._COMPONENT_ALIASES.get(part, part) for part in head.split(":")]
        canonical = ":".join(components)
        if canonical.startswith(":MEAS:SETUP:"):
            canonical = canonical.replace(":MEAS:SETUP:", ":MEAS:SET:", 1)
        return canonical

    def _process(self, cmd: str) -> bytes | None:
        parts = cmd.split(" ", 1)
        raw_head = parts[0].upper()
        query = raw_head.endswith("?")
        base = raw_head[:-1] if query else raw_head
        head = self._canonical(base) + ("?" if query else "")
        arg = parts[1].strip() if len(parts) > 1 else ""
        key_head = head[:-1] if query else head
        self.commands.append(cmd)
        if len(self.commands) > 20000:
            del self.commands[:-20000]

        if head == "*IDN?":
            return b"RIGOL TECHNOLOGIES,DS1104Z Plus,MOCK0000000000,00.04.04.SP4\n"
        if head == "*ESR?":
            return b"0\n"
        if head == "*STB?":
            return b"0\n"
        if head == "*OPC?":
            return b"1\n"
        if head == "*TST?":
            return b"0\n"
        if head == "*CLS":
            return None
        if head == ":SYST:ERR?" or head == ":SYSTEM:ERROR?":
            return b'0,"No error"\n'

        # Run control
        if head in (":RUN",):
            self.trigger_state = "RUN"
            return None
        if head in (":STOP",):
            self.trigger_state = "STOP"
            return None
        if head in (":SING", ":SINGLE"):
            self.trigger_state = "STOP"
            return None
        if head in (":TFOR", ":TFORCE"):
            self.trigger_state = "STOP"
            return None
        if head in (":AUT", ":AUTOSCALE"):
            self.trigger_state = "STOP"
            return None
        if head in (":CLEAR", ":CLE", ":DISP:CLEAR", ":DISPLAY:CLEAR"):
            return None

        # System
        if key_head in (":SYST:PON", ":SYSTEM:PON"):
            return b"LAT\n"
        if key_head in (":SYST:RAM", ":SYSTEM:RAM"):
            return b"4\n"
        if key_head in (":SYST:GAM", ":SYSTEM:GAM"):
            return b"12\n"
        if key_head in (":SYST:LOCK", ":SYST:LOCKED", ":SYSTEM:LOCKED"):
            return b"0\n"
        if key_head in (":SYST:AUTOSCALE", ":SYSTEM:AUTOSCALE"):
            return b"1\n"
        if key_head in (":SYST:BEEP", ":SYST:BEEPER", ":SYSTEM:BEEPER"):
            return b"1\n"
        if key_head in (":SYST:LANG", ":SYST:LANGUAGE", ":SYSTEM:LANGUAGE"):
            return b"ENGL\n"
        if key_head in (":SYST:SETUP", ":SYSTEM:SETUP"):
            if query:
                payload = self.setup_payload
                return f"#9{len(payload):09d}".encode() + payload + b"\n"
            # The restore path sends a block after the command; ignore content.
            return None

        # Logic analyzer
        if key_head in (":LA:STAT",):
            if query:
                return (self.la["STAT"] + "\n").encode()
            self.la["STAT"] = "1" if arg.upper() in ("ON", "1") else "0"
            return None
        if key_head == ":LA:SIZE":
            if query:
                return (self.la["SIZE"] + "\n").encode()
            self.la["SIZE"] = "LARG" if arg.upper().startswith("LARG") else "SMAL"
            return None
        if key_head == ":LA:ACT":
            if query:
                return (self.la["ACT"] + "\n").encode()
            self.la["ACT"] = arg.upper()
            return None
        if key_head == ":LA:AUTOSORT":
            if query:
                return (self.la["AUTOSORT"] + "\n").encode()
            self.la["AUTOSORT"] = "1" if arg.upper() in ("ON", "1") else "0"
            return None
        if key_head == ":LA:TCALIBRATE":
            if query:
                return (f"{self.la['TCAL']:.6e}\n").encode()
            self.la["TCAL"] = float(arg)
            return None
        if key_head.startswith(":LA:POD"):
            rest = key_head[len(":LA:POD"):]
            pod_text, _, item = rest.partition(":")
            try:
                pod = int(pod_text)
            except ValueError:
                return b"0\n" if query else None
            if item == "DISP":
                key = f"POD{pod}_DISP"
            elif item == "THR":
                key = f"POD{pod}_THR"
            else:
                return b"0\n" if query else None
            if query:
                value = self.la[key]
                if isinstance(value, float):
                    return (f"{value:.6e}\n").encode()
                return (value + "\n").encode()
            if isinstance(self.la[key], float):
                self.la[key] = float(arg)
            else:
                self.la[key] = "1" if arg.upper() in ("ON", "1") else "0"
            return None
        if key_head.startswith(":LA:DIGITAL"):
            rest = key_head[len(":LA:DIGITAL"):]
            num_text, _, item = rest.partition(":")
            try:
                number = int(num_text)
            except ValueError:
                return b"0\n" if query else None
            if item == "DISP":
                if query:
                    return (self.la["DIG_DISP"][number] + "\n").encode()
                self.la["DIG_DISP"][number] = (
                    "1" if arg.upper() in ("ON", "1") else "0"
                )
                return None
            if item == "LABEL":
                if query:
                    return (self.la["DIG_LABEL"][number] + "\n").encode()
                self.la["DIG_LABEL"][number] = arg.upper() or "No Label"
                return None
            if item == "POS":
                if query:
                    return (f"{self.la['DIG_POS'][number]}\n").encode()
                self.la["DIG_POS"][number] = int(float(arg))
                return None

        # Channels
        if key_head.startswith(":CHAN"):
            rest = key_head[len(":CHAN"):]
            ch_text, _, tail = rest.partition(":")
            item = tail.split(":", 1)[0]
            try:
                ch = int(ch_text)
            except ValueError:
                return b"0\n"
            known_channel_fields = {
                "DISP", "SCAL", "RANG", "OFFS", "COUP", "PROB", "BWL",
                "INV", "UNIT", "VERN", "TCAL",
            }
            if item not in known_channel_fields:
                if self.strict:
                    self.unknown_commands.append(cmd)
                    raise MockCommandError(cmd)
                return b"0\n" if query else None
            state = self.channels.setdefault(ch, {})
            if query:
                value = state.get(item, "0")
                if isinstance(value, float):
                    return (f"{value:.12g}\n").encode()
                return (f"{value}\n").encode()
            if item == "SCAL":
                state["SCAL"] = float(arg)
                state["RANG"] = float(arg) * 8.0
            elif item == "RANG":
                state["RANG"] = float(arg)
                state["SCAL"] = float(arg) / 8.0
            elif item == "OFFS":
                state["OFFS"] = float(arg)
            elif item == "PROB":
                state["PROB"] = float(arg)
            elif item == "DISP":
                state["DISP"] = "1" if arg.upper() in ("ON", "1") else "0"
            elif item == "INV":
                state["INV"] = "1" if arg.upper() in ("ON", "1") else "0"
            elif item == "VERN":
                state["VERN"] = "1" if arg.upper() in ("ON", "1") else "0"
            elif item == "BWL":
                state["BWL"] = arg.upper()
            elif item == "UNIT":
                text = arg.upper()
                state["UNIT"] = "VOLT" if text.startswith("VOLT") else text
            elif item == "COUP":
                state["COUP"] = arg.upper()
            elif item == "TCAL":
                state["TCAL"] = float(arg)
            return None

        # Timebase
        if key_head in (":TIM:MODE",):
            return (f"{self.timebase['MODE']}\n").encode() if query else self._set_timebase("MODE", arg)
        if key_head in (":TIM:MAIN:SCAL",):
            return (f"{self.timebase['SCAL']:.12g}\n").encode() if query else self._set_timebase("SCAL", arg, float)
        if key_head in (":TIM:MAIN:OFFS",):
            return (f"{self.timebase['OFFS']:.12g}\n").encode() if query else self._set_timebase("OFFS", arg, float)
        if key_head in (":TIM:DEL:ENAB",):
            return (f"{self.timebase['DEL_ENAB']}\n").encode() if query else self._set_timebase("DEL_ENAB", arg)
        if key_head in (":TIM:DEL:SCAL",):
            return (f"{self.timebase['DEL_SCAL']:.12g}\n").encode() if query else self._set_timebase("DEL_SCAL", arg, float)
        if key_head in (":TIM:DEL:OFFS",):
            return (f"{self.timebase['DEL_OFFS']:.12g}\n").encode() if query else self._set_timebase("DEL_OFFS", arg, float)

        # Acquisition
        if key_head in (":ACQ:TYPE",):
            return (f"{self.acq['TYPE']}\n").encode() if query else self._set_acq("TYPE", arg)
        if key_head in (":ACQ:AVER",):
            return (f"{self.acq['AVER']}\n").encode() if query else self._set_acq("AVER", arg)
        if key_head in (":ACQ:MDEP",):
            return (f"{self.acq['MDEP']}\n").encode() if query else self._set_mdepth(arg)
        if key_head in (":ACQ:SRAT",):
            return (f"{self.sample_rate:.12g}\n").encode()

        # Trigger global
        if key_head in (":TRIG:MODE",):
            return (f"{self.trigger['MODE']}\n").encode() if query else self._set_trigger("MODE", arg)
        if key_head in (":TRIG:SWE",):
            return (f"{self.trigger['SWEEP']}\n").encode() if query else self._set_trigger("SWEEP", arg)
        if key_head in (":TRIG:COUP",):
            return (f"{self.trigger['COUP']}\n").encode() if query else self._set_trigger("COUP", arg)
        if key_head in (":TRIG:HOLD",):
            return (f"{self.trigger['HOLD']:.12g}\n").encode() if query else self._set_trigger("HOLD", arg, float)
        if key_head in (":TRIG:NREJ",):
            return (f"{self.trigger['NREJ']}\n").encode() if query else self._set_trigger("NREJ", arg)
        if key_head in (":TRIG:STAT",):
            return (f"{self.trigger_state}\n").encode()
        if key_head in (":TRIG:POS",):
            return (f"{self.trigger['POS']}\n").encode()

        # Trigger sub-types
        for prefix, state, numeric in (
            (":TRIG:EDGE:", self.edge, {"LEV"}),
            (":TRIG:PULS:", self.pulse, {"WIDT", "UWID", "LWID", "LEV"}),
            (":TRIG:SLOP:", self.slope, {"TIME", "TUPP", "TLOW", "ALEV", "BLEV"}),
            (":TRIG:VID:", self.video, {"LINE", "LEV"}),
        ):
            if key_head.startswith(prefix):
                item = key_head[len(prefix):]
                if query:
                    value = state.get(item, "0")
                    if item in numeric and isinstance(value, float):
                        return (f"{value:.12g}\n").encode()
                    return (f"{value}\n").encode()
                if item in numeric:
                    state[item] = float(arg)
                elif item == "SOUR":
                    state[item] = self._norm_source(arg)
                else:
                    state[item] = arg.upper()
                return None

        # Measurements
        if key_head == ":MEAS:ITEM":
            if query:
                return b"1.234000E+00\n"
            return None
        if key_head in (":MEAS:CLE", ":MEAS:CLEAR", ":MEAS:REC", ":MEAS:RECOVER"):
            return None
        if key_head in (":MEAS:STAT:RES", ":MEAS:STAT:RESET"):
            return None
        if key_head == ":MEAS:STAT:ITEM":
            if query:
                return b"9.120000E-01\n"
            return None
        for short, key in (
            (":MEAS:SOUR", "SOUR"), (":MEAS:ADIS", "ADIS"), (":MEAS:AMSOUR", "AMSOUR"),
            (":MEAS:STAT:DIS", "STAT_DIS"), (":MEAS:STAT:DISP", "STAT_DIS"),
            (":MEAS:STAT:MODE", "STAT_MODE"),
            (":MEAS:SET:MAX", "SET_MAX"), (":MEAS:SET:MID", "SET_MID"), (":MEAS:SET:MIN", "SET_MIN"),
            (":MEAS:DSA", "DSA"), (":MEAS:DSB", "DSB"), (":MEAS:PSA", "PSA"), (":MEAS:PSB", "PSB"),
            (":MEAS:SET:DSA", "DSA"), (":MEAS:SET:DSB", "DSB"),
            (":MEAS:SET:PSA", "PSA"), (":MEAS:SET:PSB", "PSB"),
            (":MEAS:COUN:SOUR", "COUN_SOUR"),
        ):
            if key_head == short:
                if query:
                    value = self.meas[key]
                    if isinstance(value, float):
                        return (f"{value:.12g}\n").encode()
                    return (f"{value}\n").encode()
                if key in {"SOUR", "DSA", "DSB", "PSA", "PSB", "COUN_SOUR"}:
                    self.meas[key] = "OFF" if arg.upper() == "OFF" else self._norm_source(arg)
                elif key == "AMSOUR":
                    self.meas[key] = ",".join(self._norm_source(part) for part in arg.split(","))
                else:
                    self.meas[key] = arg.upper()
                return None
        if key_head == ":MEAS:COUN:VAL":
            return (f"{self.meas['COUN_VAL']:.12g}\n").encode()

        # MATH
        for short, key in (
            (":MATH:DIS", "DISP"), (":MATH:DISP", "DISP"), (":MATH:OPER", "OPER"), (":MATH:SOUR1", "SOUR1"),
            (":MATH:SOUR2", "SOUR2"), (":MATH:LSOUR1", "LSOUR1"), (":MATH:LSOUR2", "LSOUR2"),
            (":MATH:SCAL", "SCAL"), (":MATH:OFFS", "OFFS"), (":MATH:INV", "INV"),
            (":MATH:FFT:SOUR", "FFT_SOUR"), (":MATH:FFT:WIND", "FFT_WIND"),
            (":MATH:FFT:SPL", "FFT_SPL"), (":MATH:FFT:UNIT", "FFT_UNIT"),
            (":MATH:FFT:HSC", "FFT_HSC"), (":MATH:FFT:HCEN", "FFT_HCEN"),
            (":MATH:FFT:MODE", "FFT_MODE"),
        ):
            if key_head == short:
                if query:
                    value = self.math[key]
                    if isinstance(value, float):
                        return (f"{value:.12g}\n").encode()
                    return (f"{value}\n").encode()
                if key in {"SCAL", "OFFS", "FFT_HSC", "FFT_HCEN"}:
                    self.math[key] = float(arg)
                elif key in {"SOUR1", "SOUR2", "LSOUR1", "LSOUR2", "FFT_SOUR"}:
                    self.math[key] = self._norm_source(arg)
                elif key == "FFT_MODE":
                    self.math[key] = {"MEMORY": "MEM", "TRACE": "TRAC"}.get(
                        arg.upper(), arg.upper()
                    )
                else:
                    self.math[key] = arg.upper()
                return None

        # Display
        if key_head == ":DISP:DATA":
            payload = PNG_1X1
            return f"#9{len(payload):09d}".encode() + payload + b"\n"
        for short, key, numeric in (
            (":DISP:TYPE", "TYPE", False), (":DISP:GRID", "GRID", False),
            (":DISP:GRAD:TIME", "PERS", False), (":DISP:WBR", "WBR", True),
            (":DISP:GBR", "GBR", True),
        ):
            if key_head == short:
                if query:
                    value = self.display[key]
                    return (f"{value}\n").encode()
                self.display[key] = int(arg) if numeric else arg.upper()
                return None

        # Cursor
        cursor_keys = {
            ":CURS:MODE": "MODE", ":CURS:MAN:TYPE": "TYPE", ":CURS:MAN:SOUR": "SOUR",
            ":CURS:MAN:TUN": "TUNIT", ":CURS:MAN:VUN": "VUNIT",
            ":CURS:MAN:AX": "AX", ":CURS:MAN:BX": "BX", ":CURS:MAN:AY": "AY", ":CURS:MAN:BY": "BY",
        }
        if key_head in cursor_keys:
            key = cursor_keys[key_head]
            if query:
                return (f"{self.cursor[key]}\n").encode()
            if key in ("AX", "BX", "AY", "BY"):
                self.cursor[key] = int(arg)
            elif key == "SOUR":
                self.cursor[key] = self._norm_source(arg)
            else:
                self.cursor[key] = arg.upper()
            return None
        cursor_queries = {
            ":CURS:MAN:AXVALUE": -4e-6,
            ":CURS:MAN:AYVALUE": 2.0,
            ":CURS:MAN:BXVALUE": 4e-6,
            ":CURS:MAN:BYVALUE": -2.0,
            ":CURS:MAN:XDELTA": 8e-6,
            ":CURS:MAN:IXDELTA": 125000.0,
            ":CURS:MAN:YDELTA": -4.0,
        }
        if key_head in cursor_queries:
            value = cursor_queries[key_head]
            return (f"{value:.12g}\n").encode()

        # Waveform transfer
        if key_head == ":WAV:SOUR":
            if query:
                return (f"{self.wav_source}\n").encode()
            self.wav_source = arg.upper()
            return None
        if key_head == ":WAV:MODE":
            if query:
                return (f"{self.wav_mode}\n").encode()
            self.wav_mode = "NORM" if arg.upper().startswith("NORM") else arg.upper()
            self.wav_stop = self._effective_points()
            return None
        if key_head == ":WAV:FORM":
            if query:
                return (f"{self.wav_format}\n").encode()
            value = arg.upper()
            self.wav_format = "ASC" if value.startswith("ASC") else value
            return None
        if key_head == ":WAV:STAR":
            if query:
                return (f"{self.wav_start}\n").encode()
            self.wav_start = int(float(arg))
            return None
        if key_head == ":WAV:STOP":
            if query:
                return (f"{self.wav_stop}\n").encode()
            self.wav_stop = int(float(arg))
            return None
        if key_head == ":WAV:PRE":
            return self._preamble()
        if key_head == ":WAV:DATA":
            return self._waveform_data()
        if key_head in (":ETABLE1:DATA", ":ETABLE2:DATA"):
            payload = b"1,0.001,DATA\n"
            return f"#9{len(payload):09d}".encode() + payload + b"\n"

        register_prefixes = (
            ":MASK:", ":REFERENCE", ":CURS:TRAC:", ":CURS:AUTO:", ":CURS:XY:",
            ":TRIG:RUNT:", ":TRIG:WINDOWS:", ":TRIG:TIMEOUT:", ":TRIG:PATTERN:",
            ":TRIG:DURATION:", ":TRIG:DEL:", ":TRIG:SHOL:", ":TRIG:SHOLD:", ":TRIG:NEDG:",
            ":TRIG:RS232:", ":TRIG:IIC:", ":TRIG:SPI:",
            ":FUNCTION:WRECORD:", ":FUNCTION:WREPLAY:", ":DECODER",
            ":ETABLE", ":MATH:OPTION", ":MATH:FILTER",
        )
        if key_head.startswith(register_prefixes):
            suffix = key_head.rsplit(":", 1)[-1]
            allowed = True
            if key_head.startswith(":MASK:"):
                allowed = suffix in self._MASK_REGISTER_SUFFIXES
            elif any(
                key_head.startswith(prefix)
                for prefix in self._ADV_TRIGGER_PREFIXES
            ):
                allowed = suffix in self._ADV_TRIGGER_SUFFIXES
            if not allowed:
                self.unknown_commands.append(cmd)
                if self.strict:
                    raise MockCommandError(cmd)
                return b"0\n" if query else None
            if query:
                value = self.registers.get(key_head, self._default_register(key_head))
                return (value + "\n").encode()
            self.registers[key_head] = arg
            return None

        if self.strict:
            self.unknown_commands.append(cmd)
            raise MockCommandError(cmd)
        if query:
            return b"0\n"
        return None

    # -- helpers -----------------------------------------------------------

    def _default_register(self, key: str) -> str:
        if key.startswith(":MASK:"):
            item = key.split(":", 2)[2]
            return {
                "ENAB": "0", "SOUR": "CHAN1", "OPERATE": "STOP",
                "MDISPLAY": "0", "SOOUTPUT": "0", "OUTPUT": "0",
                "X": "2.000000e-02", "Y": "9.600000e-01",
                "PASSED": "0", "FAILED": "0", "TOTAL": "0",
            }.get(item, "0")
        if key.startswith(":REFERENCE"):
            rest = key[len(":REFERENCE"):]
            if rest.startswith(":"):
                return "0"
            number, _, item = rest.partition(":")
            return {
                "ENAB": "1" if number == "1" else "0",
                "SOUR": "CHAN1",
                "VSCALE": "1.000000e-01",
                "VOFFSET": "0.000000e+00",
                "COLOR": "GRAY",
                "CURRENT": "1",
            }.get(item, "0")
        if key.startswith(":CURS:TRAC:"):
            return {
                "SOUR1": "CHAN1", "SOUR2": "CHAN1",
                "AX": "100", "BX": "500", "AY": "150", "BY": "250",
            }.get(key.split(":")[-1], "0")
        if key.startswith(":CURS:AUTO:"):
            return {
                "ITEM": "ITEM5", "AX": "50", "BX": "400",
                "AY": "100", "BY": "300",
            }.get(key.split(":")[-1], "0")
        if key.startswith(":CURS:XY:"):
            return {
                "AX": "100", "BX": "300", "AY": "100", "BY": "300",
            }.get(key.split(":")[-1], "0")
        if key.startswith(":TRIG:"):
            item = key.split(":")[-1]
            if item in ("SOUR", "SCL", "SDA", "SA", "SB", "DSRC", "CSRC"):
                return "CHAN1"
            if item in ("ALEV", "BLEV", "CLEV", "DLEV", "SLEV", "LEV"):
                return "0.000000e+00"
            return "0"
        if key.startswith(":FUNCTION:WRECORD:"):
            return {
                "FEND": "2", "FMAX": "2", "FINTERVAL": "1.000000e-07",
                "PROMPT": "1", "OPERATE": "STOP", "ENAB": "0",
            }.get(key.split(":")[-1], "0")
        if key.startswith(":FUNCTION:WREPLAY:"):
            return {
                "FSTART": "1", "FEND": "1", "FMAX": "2",
                "FINTERVAL": "1.000000e-07", "MODE": "SING",
                "DIRECTION": "FORW", "OPERATE": "STOP", "FCURRENT": "1",
            }.get(key.split(":")[-1], "0")
        if key.startswith(":MATH:FILTER:"):
            item = key[len(":MATH:FILTER:"):]
            return {
                "TYPE": "LPAS", "W1": "1.000000e+03", "W2": "2.000000e+03",
            }.get(item, "0")
        if key.startswith(":MATH:OPTION:"):
            item = key[len(":MATH:OPTION:"):]
            return {
                "START": "0", "END": "1199", "INVERT": "0",
                "SENSITIVITY": "0", "DISTANCE": "3", "ASCALE": "0",
                "THRESHOLD1": "0", "THRESHOLD2": "0",
                "FX:SOUR1": "CHAN1", "FX:SOUR2": "CHAN1",
                "FX:OPERATOR": "ADD",
            }.get(item, "0")
        if key.startswith(":ETABLE"):
            item = key.split(":")[-1]
            return {
                "DISP": "0", "FORM": "HEX", "VIEW": "PACK",
                "COLUMN": "DATA", "ROW": "0", "SORT": "ASC",
            }.get(item, "0")
        if key.startswith(":DECODER"):
            rest = key[len(":DECODER"):]
            _number, _, item = rest.partition(":")
            defaults = {
                "MODE": "PAR", "DISP": "0", "FORM": "ASC", "POS": "350",
                "THR:AUTO": "1",
            }
            if item in defaults:
                return defaults[item]
            last = item.split(":")[-1]
            if last in ("TX", "RX", "CLK", "DATA", "MISO", "MOSI", "CS", "SOURCE", "SELECT", "SCL"):
                return "CHAN1"
            if last == "BAUD":
                return "9600"
            if last in ("WIDTH", "NRWIDTH"):
                return "8"
            return "0"
        return "0"

    @staticmethod
    def _norm_source(value: str) -> str:
        text = value.strip().upper()
        if text.startswith("CHANNEL"):
            return "CHAN" + text[len("CHANNEL"):]
        return text

    def _set_timebase(self, key: str, value: str, cast=None):
        self.timebase[key] = cast(value) if cast else value.upper()

    def _set_acq(self, key: str, value: str):
        self.acq[key] = value.upper()

    def _set_mdepth(self, value: str):
        text = value.strip().upper()
        if text == "AUTO":
            self.acq["MDEP"] = "AUTO"
        else:
            self.acq["MDEP"] = str(int(float(text)))
            self.points = int(float(text))
            self.wav_stop = self.points

    _MASK_REGISTER_SUFFIXES: ClassVar[set[str]] = {
        "ENAB", "ENABLE", "SOUR", "SOURCE", "OPERATE", "OPER",
        "MDISPLAY", "SOOUTPUT", "OUTPUT", "X", "Y",
        "PASSED", "FAILED", "TOTAL", "CREATE", "CRE", "RESET", "RES",
    }
    _ADV_TRIGGER_PREFIXES: ClassVar[tuple[str, ...]] = (
        ":TRIG:RUNT:", ":TRIG:WINDOWS:", ":TRIG:TIMEOUT:", ":TRIG:PATTERN:",
        ":TRIG:DURATION:", ":TRIG:DEL:", ":TRIG:SHOL:", ":TRIG:SHOLD:",
        ":TRIG:NEDG:", ":TRIG:RS232:", ":TRIG:IIC:", ":TRIG:SPI:",
    )
    _ADV_TRIGGER_SUFFIXES: ClassVar[set[str]] = {
        "SOUR", "SOURCE", "POL", "POLARITY", "WHEN", "UPPER", "WUPPER",
        "WUPP", "LOWER", "WLOWER", "WLOW", "ALEV", "ALEVEL", "A_LEVEL", "BLEV",
        "BLEVEL", "B_LEVEL", "SLOP", "SLOPE", "POS", "POSITION", "TIME", "TIM",
        "PATT", "PATTERN", "TYPE", "TUP", "TUPPER", "TLOW", "TLOWER",
        "SA", "SLOPA", "SB", "SLOPB", "DSRC", "CSRC", "STIM", "STIME",
        "HTIM", "HTIME", "IDLE", "EDGE", "LEV", "LEVEL", "PAR", "PARITY",
        "STOP", "DATA", "WIDT", "WIDTH", "BAUD", "BUSER", "SCL", "SDA",
        "AWID", "ADDR", "DIR", "CLEV", "DLEV", "SLEV", "TIMEOUT", "MODE",
        "CS", "SELECT",
    }

    _TRIGGER_MODE_REPLY: ClassVar[dict[str, str]] = {
        "EDGE": "EDGE",
        "PULSE": "PULS",
        "SLOPE": "SLOP",
        "VIDEO": "VID",
        "PATTERN": "PATT",
        "DURATION": "DUR",
        "TIMEOUT": "TIM",
        "DELAY": "DEL",
        "SETUPHOLD": "SHOL",
        "WINDOW": "WIND",
        "NEDGE": "NEDG",
    }

    def _set_trigger(self, key: str, value: str, cast=None):
        if key == "MODE":
            text = value.strip().upper()
            self.trigger[key] = self._TRIGGER_MODE_REPLY.get(text, text)
        else:
            self.trigger[key] = cast(value) if cast else value.upper()
