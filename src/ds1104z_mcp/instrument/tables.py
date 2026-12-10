"""Static SCPI tables and enum aliases for the DS1104Z-Plus.

Kept free of transport, waveform and instrument state so modules can import
tables without importing the driver implementation.
"""

from __future__ import annotations

CHANNEL_NUMBERS = (1, 2, 3, 4)
PROBE_RATIOS = (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)

MEMORY_DEPTHS_BY_CHANNELS: dict[int, tuple[int, ...]] = {
    1: (12_000, 120_000, 1_200_000, 12_000_000, 24_000_000),
    2: (6_000, 60_000, 600_000, 6_000_000, 12_000_000),
    3: (3_000, 30_000, 300_000, 3_000_000, 6_000_000),
    4: (3_000, 30_000, 300_000, 3_000_000, 6_000_000),
}

TRIGGER_MODES = {
    "EDGE": "EDGE",
    "PULSE": "PULS",
    "PULS": "PULS",
    "RUNT": "RUNT",
    "WINDOW": "WIND",
    "WIND": "WIND",
    "NEDGE": "NEDG",
    "NTHEDGE": "NEDG",
    "NEDG": "NEDG",
    "SLOPE": "SLOP",
    "SLOP": "SLOP",
    "VIDEO": "VID",
    "VID": "VID",
    "PATTERN": "PATT",
    "PATT": "PATT",
    "DELAY": "DEL",
    "DEL": "DEL",
    "TIMEOUT": "TIM",
    "TIM": "TIM",
    "DURATION": "DUR",
    "DUR": "DUR",
    "SETUPHOLD": "SHOL",
    "SHOLD": "SHOL",
    "SHOL": "SHOL",
    "RS232": "RS232",
    "I2C": "IIC",
    "IIC": "IIC",
    "SPI": "SPI",
}

TRIGGER_SWEEPS = {"AUTO": "AUTO", "NORMAL": "NORM", "NORM": "NORM", "SINGLE": "SING", "SING": "SING"}

TRIGGER_COUPLINGS = {
    "AC": "AC",
    "DC": "DC",
    "LFREJECT": "LFR",
    "LFR": "LFR",
    "HFREJECT": "HFR",
    "HFR": "HFR",
}

EDGE_SLOPES = {"POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG", "RFAL": "RFAL", "RFALL": "RFAL", "RF": "RFAL"}
PULSE_WHEN = {
    "PGR": "PGR", "PGREATER": "PGR",
    "PLES": "PLES", "PLESS": "PLES",
    "NGR": "NGR", "NGREATER": "NGR",
    "NLES": "NLES", "NLESS": "NLES",
    "PGL": "PGL", "PGLESS": "PGL",
    "NGL": "NGL", "NGLESS": "NGL",
}
SLOPE_WHEN = PULSE_WHEN
SLOPE_WINDOWS = {"TA": "TA", "TB": "TB", "TAB": "TAB"}
VIDEO_POLARITIES = {"POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG"}
VIDEO_SYNCS = {"ODDF": "ODDF", "ODDFIELD": "ODDF", "EVEN": "EVEN", "EVENFIELD": "EVEN", "LINE": "LINE", "ALLINES": "ALIN", "ALIN": "ALIN"}
VIDEO_STANDARDS = {"PALS": "PALS", "PALSECAM": "PALS", "NTSC": "NTSC", "480P": "480P", "576P": "576P"}
ACQ_TYPES = {"NORMAL": "NORM", "NORM": "NORM", "AVERAGE": "AVER", "AVER": "AVER", "PEAK": "PEAK", "HIGH_RESOLUTION": "HRES", "HRES": "HRES"}
DISPLAY_TYPES = {"VECTORS": "VECT", "VECT": "VECT", "DOTS": "DOTS"}
DISPLAY_GRIDS = {"FULL": "FULL", "HALF": "HALF", "NONE": "NONE"}
PERSISTENCE = {"MIN": "MIN", "0.1": "0.1", "0.2": "0.2", "0.5": "0.5", "1": "1", "5": "5", "10": "10", "INFINITE": "INF", "INF": "INF"}
MATH_OPERATORS = {
    "ADD": "ADD", "SUBTRACT": "SUBT", "SUBT": "SUBT",
    "MULTIPLY": "MULT", "MULT": "MULT", "DIVISION": "DIV", "DIV": "DIV",
    "AND": "AND", "OR": "OR", "XOR": "XOR", "NOT": "NOT",
    "FFT": "FFT", "INTG": "INTG", "INTEGRATE": "INTG",
    "DIFF": "DIFF", "SQRT": "SQRT", "LOG": "LOG", "LN": "LN",
    "EXP": "EXP", "ABS": "ABS", "FILTER": "FILT", "FILT": "FILT",
}
MATH_LOGIC = {"AND", "OR", "XOR", "NOT"}
FFT_WINDOWS = {"RECT": "RECT", "RECTANGLE": "RECT", "BLACKMAN": "BLAC", "BLAC": "BLAC", "HANN": "HANN", "HANNING": "HANN", "HAMMING": "HAMM", "HAMM": "HAMM", "FLATTOP": "FLAT", "FLAT": "FLAT", "TRIANGLE": "TRI", "TRI": "TRI"}
FFT_UNITS = {"VRMS": "VRMS", "DB": "DB"}
FFT_MODES = {"TRACE": "TRAC", "TRAC": "TRAC", "MEMORY": "MEM", "MEM": "MEM"}
CURSOR_MODES = {"OFF": "OFF", "MANUAL": "MAN", "MAN": "MAN", "TRACK": "TRAC", "TRAC": "TRAC", "AUTO": "AUTO", "XY": "XY"}
CURSOR_TYPES = {"X": "X", "Y": "Y"}
CURSOR_X_UNITS = {"S": "S", "HZ": "HZ", "DEGREE": "DEGR", "DEGR": "DEGR", "PERCENT": "PERC", "PERC": "PERC"}
CURSOR_Y_UNITS = {"SOURCE": "SOUR", "SOUR": "SOUR", "PERCENT": "PERC", "PERC": "PERC"}
CURSOR_AUTO_ITEMS = {
    "OFF": "OFF", "ITEM1": "ITEM1", "ITEM2": "ITEM2", "ITEM3": "ITEM3",
    "ITEM4": "ITEM4", "ITEM5": "ITEM5",
}
REF_COLORS = {
    "GRAY": "GRAY", "GREY": "GRAY",
    "GREEN": "GREEn", "GREE": "GREEn",
    "LBLUE": "LBLue", "LIGHTBLUE": "LBLue",
    "MAGENTA": "MAGenta", "MAG": "MAGenta",
    "ORANGE": "ORANge", "ORAN": "ORANge",
}
DECODER_MODES = {
    "PAR": "PAR", "PARALLEL": "PAR",
    "UART": "UART", "RS232": "UART",
    "IIC": "IIC", "I2C": "IIC",
    "SPI": "SPI",
}
# Generic advanced-trigger parameter maps (manual sections 2-176 .. 2-215).
TRIGGER_PARAM_PREFIX = {
    "RUNT": ":TRIGger:RUNT",
    "WIND": ":TRIGger:WINDows",
    "TIM": ":TRIGger:TIMeout",
    "PATT": ":TRIGger:PATTern",
    "DUR": ":TRIGger:DURATion",
    "DEL": ":TRIGger:DELay",
    "SHOL": ":TRIGger:SHOLd",
    "NEDG": ":TRIGger:NEDGe",
    "RS232": ":TRIGger:RS232",
    "IIC": ":TRIGger:IIC",
    "SPI": ":TRIGger:SPI",
}
TRIGGER_PARAM_NAMES = {
    "RUNT": {
        "source": "SOURce", "polarity": "POLarity", "when": "WHEN",
        "upper": "WUPPer", "lower": "WLOWer", "a_level": "ALEVel",
        "b_level": "BLEVel",
    },
    "WIND": {
        "source": "SOURce", "slope": "SLOPe", "position": "POSition",
        "time": "TIMe", "a_level": "ALEVel", "b_level": "BLEVel",
    },
    "TIM": {"source": "SOURce", "slope": "SLOPe", "time": "TIMe"},
    "PATT": {"pattern": "PATTern"},
    "DUR": {
        "source": "SOURce", "type": "TYPe", "when": "WHEN",
        "upper": "TUPPer", "lower": "TLOWer",
    },
    "DEL": {
        "source_a": "SA", "slope_a": "SLOPA", "source_b": "SB",
        "slope_b": "SLOPB", "type": "TYPe", "upper": "TUPPer",
        "lower": "TLOWer",
    },
    "SHOL": {
        "data_source": "DSrc", "clock_source": "CSrc", "slope": "SLOPe",
        "pattern": "PATTern", "type": "TYPe", "setup_time": "STIMe",
        "hold_time": "HTIMe",
    },
    "NEDG": {
        "source": "SOURce", "slope": "SLOPe", "idle": "IDLE",
        "edge": "EDGE", "level": "LEVel",
    },
    "RS232": {
        "source": "SOURce", "when": "WHEN", "parity": "PARity",
        "stop": "STOP", "data": "DATA", "width": "WIDTh", "baud": "BAUD",
        "baud_user": "BUSer", "level": "LEVel",
    },
    "IIC": {
        "scl": "SCL", "sda": "SDA", "when": "WHEN",
        "address_width": "AWIDth", "address": "ADDRess",
        "direction": "DIRection", "data": "DATA",
        "clock_level": "CLEVel", "data_level": "DLEVel",
    },
    "SPI": {
        "scl": "SCL", "sda": "SDA", "when": "WHEN", "width": "WIDTh",
        "data": "DATA", "timeout": "TIMeout", "slope": "SLOPe",
        "clock_level": "CLEVel", "data_level": "DLEVel",
        "select_level": "SLEVel", "mode": "MODE", "cs": "CS",
    },
}
# Trigger modes whose source can be queried.  DURATION is absent on purpose:
# every DURATION parameter query times out on 00.04.05.SP2, so its source set
# is treated as unknown and memory-depth changes are refused while it is
# selected.  Pattern returns 4 fields with all digital channels off, 20 fields
# (CH1..CH4, D0..D15) when any digital channel is enabled.
TRIGGER_SOURCE_PARAM_NAMES = frozenset(
    {
        "source", "scl", "sda", "cs", "clk", "miso", "mosi", "tx", "rx",
        "source_a", "source_b", "data_source", "clock_source",
    }
)
TRIGGER_SOURCE_QUERIES = {
    "EDGE": {"source": ":TRIGger:EDGe:SOURce?"},
    "PULS": {"source": ":TRIGger:PULSe:SOURce?"},
    "SLOP": {"source": ":TRIGger:SLOPe:SOURce?"},
    "VID": {"source": ":TRIGger:VIDeo:SOURce?"},
    "RUNT": {"source": ":TRIGger:RUNT:SOURce?"},
    "WIND": {"source": ":TRIGger:WINDows:SOURce?"},
    "TIM": {"source": ":TRIGger:TIMeout:SOURce?"},
    "PATT": {"pattern": ":TRIGger:PATTern:PATTern?"},
    "DEL": {"source_a": ":TRIGger:DELay:SA?", "source_b": ":TRIGger:DELay:SB?"},
    "SHOL": {
        "data_source": ":TRIGger:SHOLd:DSrc?",
        "clock_source": ":TRIGger:SHOLd:CSrc?",
    },
    "NEDG": {"source": ":TRIGger:NEDGe:SOURce?"},
    "RS232": {"source": ":TRIGger:RS232:SOURce?"},
    "IIC": {"scl": ":TRIGger:IIC:SCL?", "sda": ":TRIGger:IIC:SDA?"},
    "SPI": {"scl": ":TRIGger:SPI:SCL?", "sda": ":TRIGger:SPI:SDA?"},
}
PATTERN_STATES = frozenset({"H", "L", "X", "R", "F"})
# Parameter queries that are known to time out on 00.04.05.SP2.
TRIGGER_PARAM_QUERY_SKIP = {
    ("DUR", "source"), ("DUR", "type"), ("DUR", "when"),
    ("DUR", "upper"), ("DUR", "lower"), ("PATT", "level"),
}
TRIGGER_VALUE_ALIASES: dict[tuple[str, str], dict[str, str]] = {
    ("RUNT", "when"): {
        "NONE": "NONE", "GREATER": "GREATER", "GRE": "GREATER",
        "LESS": "LESS", "GLESS": "GLESS", "GLES": "GLESS",
    },
    ("RUNT", "polarity"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG",
    },
    ("WIND", "position"): {
        "ENTER": "ENTER", "ENT": "ENTER", "EXIT": "EXIT",
        "TIME": "TIME", "TIM": "TIME",
    },
    ("WIND", "slope"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG",
        "NEGATIVE": "NEG", "RISE": "POS", "FALL": "NEG",
        "RFAL": "RFAL", "RFALL": "RFAL", "RF": "RFAL",
    },
    ("TIM", "slope"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG",
        "RFAL": "RFAL", "RFALL": "RFAL", "RF": "RFAL",
    },
    ("DUR", "when"): {
        "GREATER": "GREATER", "GRE": "GREATER", "LESS": "LESS",
        "GLESS": "GLESS", "GLES": "GLESS",
    },
    ("DEL", "type"): {
        "GREATER": "GREATER", "GRE": "GREATER", "LESS": "LESS",
        "GLESS": "GLESS", "GLES": "GLESS", "GOUT": "GOUT",
    },
    ("DEL", "slope_a"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG",
    },
    ("DEL", "slope_b"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG",
    },
    ("SHOL", "type"): {
        "SETUP": "SETUP", "SET": "SETUP",
        "HOLD": "HOLD", "HOL": "HOLD",
        "SETHOLD": "SETHOLD", "SETHOL": "SETHOLD", "BOTH": "SETHOLD",
    },
    ("SHOL", "slope"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG",
    },
    ("NEDG", "slope"): {
        "POS": "POS", "POSITIVE": "POS", "NEG": "NEG", "NEGATIVE": "NEG",
    },
    ("RS232", "parity"): {"NONE": "NONE", "ODD": "ODD", "EVEN": "EVEN"},
    ("RS232", "stop"): {"1": "1", "1.5": "1.5", "2": "2"},
    ("IIC", "direction"): {
        "READ": "READ", "WRITE": "WRIT", "WRIT": "WRIT",
    },
    ("SPI", "when"): {
        "CS": "CS", "TIMEOUT": "TIMEOUT", "TIME": "TIMEOUT", "TIM": "TIMEOUT",
    },
}
DECODER_PARAM_NAMES = {
    "UART": {
        "tx": "TX", "rx": "RX", "polarity": "POLarity", "endian": "ENDian",
        "baud": "BAUD", "width": "WIDTh", "stop": "STOP", "parity": "PARity",
    },
    "IIC": {"clk": "CLK", "data": "DATA", "address": "ADDRess"},
    "SPI": {
        "clk": "CLK", "miso": "MISO", "mosi": "MOSI", "cs": "CS",
        "select": "SELect", "mode": "MODE", "timeout": "TIMeout",
        "polarity": "POLarity", "edge": "EDGE", "endian": "ENDian",
        "width": "WIDTh",
    },
    "PAR": {
        "clk": "CLK", "edge": "EDGE", "width": "WIDTh", "bitx": "BITX",
        "source": "SOURce", "polarity": "POLarity", "nreject": "NREJect",
        "nrtime": "NRTime", "ccomp": "CCOMpensation", "plot": "PLOT",
    },
}

# The 37 measurement parameters, short form accepted by the instrument.
MEASUREMENT_ITEMS: dict[str, str] = {
    "VMAX": "VMAX",
    "VMIN": "VMIN",
    "VPP": "VPP",
    "VTOP": "VTOP",
    "VBASE": "VBAS",
    "VBAS": "VBAS",
    "VAMP": "VAMP",
    "VAVG": "VAVG",
    "VRMS": "VRMS",
    "OVERSHOOT": "OVER",
    "OVER": "OVER",
    "PRESHOOT": "PRES",
    "PRES": "PRES",
    "MAREA": "MAR",
    "MAR": "MAR",
    "MPAREA": "MPAR",
    "MPAR": "MPAR",
    "PERIOD": "PER",
    "PER": "PER",
    "FREQUENCY": "FREQ",
    "FREQ": "FREQ",
    "RISETIME": "RTIM",
    "RTIME": "RTIM",
    "RTIM": "RTIM",
    "FALLTIME": "FTIM",
    "FTIME": "FTIM",
    "FTIM": "FTIM",
    "PWIDTH": "PWID",
    "PWID": "PWID",
    "NWIDTH": "NWID",
    "NWID": "NWID",
    "PDUTY": "PDUT",
    "PDUT": "PDUT",
    "NDUTY": "NDUT",
    "NDUT": "NDUT",
    "RDELAY": "RDEL",
    "RDEL": "RDEL",
    "FDELAY": "FDEL",
    "FDEL": "FDEL",
    "RPHASE": "RPHA",
    "RPHA": "RPHA",
    "FPHASE": "FPHA",
    "FPHA": "FPHA",
    "TVMAX": "TVMAX",
    "TVMIN": "TVMIN",
    "PSLEWRATE": "PSLEW",
    "PSLEW": "PSLEW",
    "NSLEWRATE": "NSLEW",
    "NSLEW": "NSLEW",
    "VUPPER": "VUP",
    "VUP": "VUP",
    "VMID": "VMID",
    "VLOWER": "VLOW",
    "VLOW": "VLOW",
    "VARIANCE": "VARI",
    "VARI": "VARI",
    "PVRMS": "PVRMS",
    "PVRM": "PVRMS",
    "PPULSES": "PPUL",
    "PPUL": "PPUL",
    "NPULSES": "NPUL",
    "NPUL": "NPUL",
    "PEDGES": "PEDG",
    "PEDG": "PEDG",
    "NEDGES": "NEDG",
    "NEDG": "NEDG",
}
TWO_SOURCE_ITEMS = {"RDEL", "FDEL", "RPHA", "FPHA"}

# 00.04.05.SP2 accepts the short forms for delays but not for phases: sending
# "RPHA"/"FPHA" makes the query time out.  Always put the manual's full names
# on the wire, while keeping the short names in the public API.
MEASUREMENT_SCPI_NAMES = {
    "RDEL": "RDELay",
    "FDEL": "FDELay",
    "RPHA": "RPHase",
    "FPHA": "FPHase",
}

MEASUREMENT_STATS = {
    "MAX": "MAX",
    "MAXIMUM": "MAX",
    "MIN": "MIN",
    "MINIMUM": "MIN",
    "CURRENT": "CURR",
    "CURR": "CURR",
    "CUR": "CURR",
    "AVERAGE": "AVER",
    "AVER": "AVER",
    "DEVIATION": "DEV",
    "DEV": "DEV",
}

__all__ = [
    "ACQ_TYPES",
    "CHANNEL_NUMBERS",
    "CURSOR_AUTO_ITEMS",
    "CURSOR_MODES",
    "CURSOR_TYPES",
    "CURSOR_X_UNITS",
    "CURSOR_Y_UNITS",
    "DECODER_MODES",
    "DECODER_PARAM_NAMES",
    "DISPLAY_GRIDS",
    "DISPLAY_TYPES",
    "EDGE_SLOPES",
    "FFT_MODES",
    "FFT_UNITS",
    "FFT_WINDOWS",
    "MATH_LOGIC",
    "MATH_OPERATORS",
    "MEASUREMENT_ITEMS",
    "MEASUREMENT_SCPI_NAMES",
    "MEASUREMENT_STATS",
    "MEMORY_DEPTHS_BY_CHANNELS",
    "PATTERN_STATES",
    "PERSISTENCE",
    "PROBE_RATIOS",
    "PULSE_WHEN",
    "REF_COLORS",
    "SLOPE_WHEN",
    "SLOPE_WINDOWS",
    "TRIGGER_COUPLINGS",
    "TRIGGER_MODES",
    "TRIGGER_PARAM_NAMES",
    "TRIGGER_PARAM_PREFIX",
    "TRIGGER_PARAM_QUERY_SKIP",
    "TRIGGER_SOURCE_PARAM_NAMES",
    "TRIGGER_SOURCE_QUERIES",
    "TRIGGER_SWEEPS",
    "TRIGGER_VALUE_ALIASES",
    "TWO_SOURCE_ITEMS",
    "VIDEO_POLARITIES",
    "VIDEO_STANDARDS",
    "VIDEO_SYNCS",
]
