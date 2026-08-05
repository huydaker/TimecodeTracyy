# PyroTimecode Server Protocol v1

## Nguyên tắc

Server chỉ chuyển lịch chạy, trạng thái và heartbeat. Server không có message kích cue hoặc kích pháo.

Mỗi kết nối WebSocket phải gửi message xác thực đầu tiên:

```json
{
  "type": "auth",
  "token": "ROLE_TOKEN",
  "device_id": "FOH-01",
  "protocol_version": 1
}
```

## Endpoints

- Master: `/ws/master/{show_id}`
- Node: `/ws/node/{show_id}/{node_id}`
- Viewer: `/ws/view/{show_id}`

## Luồng chuẩn

1. Master gửi `prepare_run`.
2. Node nhận cấu hình, kiểm tra local clock/output rồi gửi `node_ready`.
3. Master gửi `arm`.
4. Master gửi `start_run` với `music_t0_unix_ms` ở tương lai.
5. Server đổi thành `run_schedule` và chuyển cho Node/Viewer.
6. Master gửi `clock_anchor` thưa để giám sát và hỗ trợ viewer.
7. Node chạy local clock; không chạy theo thời điểm packet đến.

## Master messages

### prepare_run

```json
{
  "type": "prepare_run",
  "sequence": 1,
  "run_id": "SHOW-001",
  "fps": "25",
  "drop_frame": false,
  "music_offset_frames": 90000,
  "preroll_frames": 1500,
  "duration_frames": 112500,
  "required_nodes": ["NODE-01"],
  "audio_sha256": null
}
```

### arm

```json
{
  "type": "arm",
  "sequence": 2,
  "run_id": "SHOW-001"
}
```

### start_run

`music_t0_unix_ms` là lúc sample đầu tiên của nhạc phải bắt đầu.

```json
{
  "type": "start_run",
  "sequence": 3,
  "run_id": "SHOW-001",
  "music_t0_unix_ms": 1785934800000,
  "expires_at_unix_ms": 1785934860000
}
```

### clock_anchor

```json
{
  "type": "clock_anchor",
  "sequence": 4,
  "run_id": "SHOW-001",
  "absolute_frame": 88500,
  "source_unix_ms": 1785934740000,
  "running": true,
  "state": "PREROLL"
}
```

### pause / resume / stop / finished

Tất cả đều cần `sequence` mới hơn và đúng `run_id`.

## Node messages

### node_ready

```json
{
  "type": "node_ready",
  "sequence": 1,
  "run_id": "SHOW-001",
  "clock_state": "LOCKED",
  "output_state": "READY",
  "fps": "25",
  "details": "Local clock and LTC output ready"
}
```

### node_status

```json
{
  "type": "node_status",
  "sequence": 2,
  "run_id": "SHOW-001",
  "local_frame": 92512,
  "clock_state": "LOCKED",
  "output_state": "ACTIVE",
  "network_state": "ONLINE",
  "measured_drift_frames": 0.1,
  "local_unix_ms": 1785934900480
}
```

## Sequence

Master sequence phải tăng tuyệt đối trong một phiên. Packet cũ hoặc packet trùng bị từ chối bằng `STALE_SEQUENCE`.

## Không được thêm

Không thêm message kiểu `fire`, `trigger_cue`, `ignite` hoặc API HTTP kích trực tiếp. Hệ thống firing chuyên dụng tự xử lý cue theo LTC/MTC tạo tại Remote Node.
