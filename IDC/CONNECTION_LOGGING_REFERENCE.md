# Connection Logging Reference - Inking Detection System (Simplified)

## Overview
This document lists simplified connection logging. Only critical failures are logged:
1. **Host/Port Connection Failure** - Invalid or unreachable host:port
2. **Sudden Disconnect** - Mapper.NET unexpectedly disconnected

Logs are created in:
- **UNC Path:** `\\myse02nfcifs\ISMF_InkDot\Log\{TINK_ID}\{YYYYMMDD}.log`
- **Local Fallback:** `{APP_DIR}\logs\{TINK_ID}\{YYYYMMDD}.log` (if UNC unavailable)

---

## STARTUP SEQUENCE LOGS

### 1. Server Initialization
```
[DEBUG] ✅ Connection Server started on 127.0.0.1:8888
[DEBUG] ✅ Server listening on 127.0.0.1:8888
```
**Meaning:** Network server successfully bound and listening for connections

---

## CONNECTION ESTABLISHMENT LOGS

### 1. Connection Session Start
```
================================================================================
[INFO] [CONNECTION_SESSION_START]
[INFO]   [LOG_FILE] \\myse02nfcifs\ISMF_InkDot\Log\TINK04\20260604.log
[INFO]   [TIMESTAMP] 2026-06-04T14:30:45.123456
================================================================================
```
**Meaning:** New connection session initialized

---

### 2. Connection Established
```
[INFO] [CONNECTION_ESTABLISHED]
[INFO]   [SERVER_HOST] DESKTOP-INKING01
[INFO]   [SERVER_BIND] 127.0.0.1:8888
[INFO]   [TIMESTAMP] 2026-06-04T14:30:45.456789
[INFO]   [CLIENT_IP] 192.168.1.100
[INFO]   [CLIENT_PORT] 50001
[INFO]   [CONNECTION_STATUS] External software connected
```
**Meaning:** Connection successfully established with Mapper.NET

---

## DURING NORMAL OPERATION

### 1. Command Received
```
[DEBUG] [COMMAND_RECEIVED] #1: START_LOT CMD=MACH_CMD...
```
**Meaning:** Command from Mapper.NET received

---

### 2. Response Sent
```
[DEBUG] [RESPONSE_SENT] Response sent successfully
```
**Meaning:** Response sent to Mapper.NET

---

### 3. Heartbeat (Every 60 seconds idle)
```
[DEBUG] [HEARTBEAT_SENT] #1 to 192.168.1.100:50001
```
**Meaning:** Keep-alive ping sent

---

## CRITICAL FAILURE LOGS

### 1. Host/Port Connection Failed
```
[WARNING] [CONNECTION_FAILED] Cannot connect to host 127.0.0.1:8888 (Invalid host or port)
```
**Meaning:** Cannot connect to configured host:port address

**Causes:**
- Invalid host address
- Port already in use
- Service not listening on specified port

**Action:** Verify `config.json` network settings

---

### 2. Mapper.NET Suddenly Disconnected
```
[WARNING] [CONNECTION_LOST] Mapper.NET suddenly disconnected: ConnectionResetError
```
**Meaning:** Mapper.NET disconnected unexpectedly

**Causes:**
- Mapper.NET crashed
- Network interrupted
- Process was killed
- Abnormal termination

**Action:** Mapper.NET should reconnect automatically

---

## CONNECTION CLOSE SEQUENCE

### 1. Connection Closed Summary
```
[INFO] [CONNECTION_CLOSED]
[INFO]   [TIMESTAMP] 2026-06-04T14:45:30.890123
[INFO]   [DURATION_SECONDS] 300.5
[INFO]   [TOTAL_COMMANDS] 125
[INFO]   [HEARTBEATS_SENT] 5
[INFO]   [STATUS] Waiting for reconnection...
[INFO] ================================================================================
[INFO] [CONNECTION_SESSION_END]
[INFO]   [TIMESTAMP] 2026-06-04T14:45:30.890123
[INFO] ================================================================================
```
**Meaning:** Connection closed with session statistics

---

## DEBUG LOGS (Minor Issues - Ignored)

These are logged at DEBUG level and don't require action:
```
[DEBUG] [OS_ERROR] 10060: Connection stays alive
[DEBUG] [MINOR_ERROR] TimeoutError: timed out - Connection stays alive
```
**Meaning:** Minor errors that don't affect connection stability

---

## LOG LEVELS

- `[DEBUG]` - Detailed info (commands, heartbeats, minor errors)
- `[INFO]` - Connection established, closed, session start/end
- `[WARNING]` - Critical failures (host/port, sudden disconnect)

---

## QUICK TROUBLESHOOTING

| Issue | Log Message | Solution |
|-------|-----------|----------|
| Can't connect | `[CONNECTION_FAILED] Cannot connect to host...` | Check host:port in config.json |
| Mapper crashed | `[CONNECTION_LOST] suddenly disconnected: ConnectionResetError` | Restart Mapper.NET |
| No log file | See ERROR in console | Check UNC path or local logs directory |

