# Instrument method ownership (M0)

Generated from `src/ds1104z_mcp/instrument/core.py`. This is a planning map,
not a requirement to move every method. `facade/keep` stays in the
public `DS1104Z` facade for this refactor.

## capture/waveform

- `capture`

## channel/timebase

- `acquisition`
- `channel`
- `channels`
- `timebase`

## cursor

- `cursor_auto_status`
- `cursor_status`
- `cursor_track_status`
- `cursor_xy_status`

## decoder/event-table

- `decoder_status`
- `event_table_data`
- `event_table_status`

## facade/keep

- `active_analog_channels`
- `active_digital_groups`
- `autoscale`
- `clear_display`
- `configure_acquisition`
- `configure_channel`
- `configure_cursor_auto`
- `configure_cursor_track`
- `configure_cursor_xy`
- `configure_decoder`
- `configure_digital_channel`
- `configure_display`
- `configure_edge_trigger`
- `configure_event_table`
- `configure_fft`
- `configure_la`
- `configure_manual_cursor`
- `configure_mask`
- `configure_math`
- `configure_math_option`
- `configure_measurement`
- `configure_playback`
- `configure_pulse_trigger`
- `configure_record`
- `configure_reference`
- `configure_slope_trigger`
- `configure_timebase`
- `configure_trigger`
- `configure_trigger_params`
- `configure_video_trigger`
- `force_trigger`
- `iter_recorded_frame_arrays`
- `iter_recorded_frames`
- `optional_warnings`
- `restore_setup`
- `run`
- `screenshot`
- `setup_stream`
- `single`
- `stop`
- `system_status`
- `wait_for_stop`

## la/digital

- `digital_capture`
- `la_status`

## mask/ref

- `mask_status`
- `reference_status`

## math/display

- `display_status`
- `math_option_status`
- `math_status`

## measurement

- `frequency_counter`
- `measure`
- `measure_statistics`
- `measurement_status`

## record/playback

- `playback_control`
- `playback_frame`
- `read_recorded_frame`
- `record_control`
- `record_status`

## system/info

- `clear_status`
- `close`
- `error_queue`
- `refresh_idn`
- `self_test`

## trigger

- `edge_trigger`
- `pulse_trigger`
- `slope_trigger`
- `trigger_global`
- `trigger_info`
- `trigger_params_status`
- `trigger_state`
- `video_trigger`
