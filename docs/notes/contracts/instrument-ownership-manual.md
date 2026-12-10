# Instrument ownership map (M4b, manual)

Generated prefixes in `instrument-ownership.md` are only a rough planning aid.
This is the reviewable map for the domain split.

| Domain | Implementation module | Public wrappers / moved methods | Boundary |
|---|---|---|---|
| helpers | `instrument/helpers.py` | `_fmt`, `_scpi_token`, `_onoff`, `_parse_bool`, `_lookup`, `_measurement_item`, `_is_num`, `normalize_source` | Pure; no instrument state |
| channel | `instrument/channel.py` | `channel`, `channels`, `configure_channel` | Wrappers stay on DS1104Z |
| timebase | `instrument/channel.py` | `timebase`, `configure_timebase` | Wrappers stay on DS1104Z |
| measurement | `instrument/measurement.py` | measure/statistics/config/frequency counter | Guards/finally stay in domain implementation |
| display/cursor | `instrument/display.py` | display/manual/track/auto/XY status/config | screenshot stays core |
| decoder/event table | `instrument/decoder.py` | decoder status/config + event table status/config/data | software decode stays separate |
| trigger commands | future | global/edge/pulse/slope/video/advanced params | source budget/restore stays core |
| LA/acquisition leaves | future | LA/config/digital-channel; acquisition query | configure_acquisition/restore stays core |
| record/playback | future | config/playback/frame iterators | timers, long-capture coordination stay core |
| optional math/mask/ref | future | may remain core | not required for M4b |
| system/status/coordination | `core.py` (keep) | identity, status, error queue, setup, run control, `_safe*`, trigger/LA budget | never moved in M4b |

`ctx` is the live `DS1104Z` instance, typed by the narrow `InstrumentContext`
Protocol. It is not a copied state object; transport/IDN/warnings/timers are
read through the facade each call.
