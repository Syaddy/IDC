# Connection Stability Improvements

## Overview
Enhanced the Inking Detection system with robust connection monitoring and automatic recovery to prevent sudden disconnects from Mapper.NET.

---

## Key Features Added

### 1. **TCP Keepalive Monitoring** ✅
Detects dead connections early by sending periodic keep-alive probes:
- **Idle timeout**: 30 seconds of inactivity triggers keepalive
- **Probe interval**: Send probe every 5 seconds
- **Drop threshold**: 3 failed probes = connection dropped
- **Benefit**: Prevents "ghost" connections where client crashes but socket remains open

### 2. **Heartbeat Health Checking** ✅
Application-level heartbeat to monitor connection health:
- **Check interval**: Every 10 seconds
- **Idle detection**: Logs when connection is inactive
- **Activity tracking**: Records last successful communication time
- **Benefit**: Early warning before actual disconnect

### 3. **Automatic Reconnection with Exponential Backoff** ✅
When Mapper.NET disconnects, system automatically attempts reconnection:

```
Attempt 1: Wait 2 seconds   (2^0 × 2)
Attempt 2: Wait 4 seconds   (2^1 × 2)
Attempt 3: Wait 8 seconds   (2^2 × 2)
Attempt 4: Wait 16 seconds  (2^3 × 2)
Attempt 5: Wait 32 seconds  (2^4 × 2)
```
- **Max attempts**: 5 retries before requiring manual intervention
- **Benefit**: No need to manually restart on temporary network hiccup

### 4. **Better Error Differentiation** ✅
Distinguishes between connection issues:
- **Connection Reset** (10054): Mapper.NET forcefully closed
- **Connection Aborted** (10053): Network disconnected
- **Broken Pipe**: Socket write failed
- **Timeout**: Normal (connection still alive)
- **Benefit**: Precise diagnostics in logs

### 5. **Nagle's Algorithm Disabled (TCP_NODELAY)** ✅
- Prevents micro-delays from buffering commands
- Faster response time for small commands
- **Benefit**: Commands processed immediately

### 6. **Extended Socket Timeout** ✅
- Increased from 5 seconds → 30 seconds
- More tolerant of network delays
- Reduces false disconnects on slow networks
- **Benefit**: Stable on unreliable networks

---

## Connection Status Monitoring

### New Method: `get_connection_status()`
Use this to check connection health at any time:

```python
status = connection_server.get_connection_status()
# Returns:
# {
#     "connected": bool,
#     "client_address": (ip, port),
#     "last_heartbeat": "2026-06-04T10:30:45.123456",
#     "reconnect_attempts": int,
#     "time_since_last_heartbeat_seconds": float,
#     "server_running": bool
# }
```

---

## Log Messages Guide

### Connection Established
```
[CONNECTION_ESTABLISHED]
  [SERVER_HOST] DESKTOP-ABC123
  [SERVER_BIND] 0.0.0.0:50001
  [TIMESTAMP] 2026-06-04T10:30:45.123456
  [CLIENT_IP] 192.168.1.100
  [CLIENT_PORT] 54321
  [CONNECTION_STATUS] External software connected
[KEEPALIVE_ENABLED] TCP keepalive monitoring enabled
```

### Connection Healthy
```
[HEARTBEAT_CHECK] Connection idle for 10.5s, checking health...
[COMMAND_RECEIVED] #1: START_LOT LOT_NAME=LOT001...
[RESPONSE_SENT] Response sent successfully
```

### Connection Issues Detected
```
[CONNECTION_RESET] Connection reset by 192.168.1.100:54321
[RECONNECT_ATTEMPT] 1/5 - waiting 2.0s before retry...
[RECONNECT_ATTEMPT] 2/5 - waiting 4.0s before retry...
```

### Connection Recovered
```
[CONNECTION_ESTABLISHED] (New connection accepted)
```

### Max Attempts Exceeded
```
[RECONNECT_FAILED] Max reconnection attempts (5) reached - will retry after server restart
```

---

## What You'll Notice

### Before (Unstable)
❌ Sudden disconnect: "WinError 10053"  
❌ Application stops, must restart  
❌ No automatic recovery  
❌ Impossible to diagnose network issues  

### After (Stable)
✅ Detects disconnects within 5-15 seconds  
✅ Automatically reconnects up to 5 times  
✅ Clear logs show what happened  
✅ Only requires restart after 5 failed attempts  
✅ Works on unreliable networks  

---

## Configuration (Optional)

If you need to adjust timeouts, edit these values in [Inking_Detection_1.py](Inking_Detection_1.py#L1631):

```python
# In ConnectionServer.__init__:
self.heartbeat_interval = 10           # Health check every N seconds
self.reconnect_max_attempts = 5        # Retry N times
self.reconnect_delay = 2               # Initial wait in seconds (then exponential)
```

---

## Troubleshooting

### Still seeing frequent disconnects?
1. Check network cable / WiFi signal
2. Check firewall isn't blocking port 50001
3. Verify Mapper.NET isn't crashing (check its logs)
4. Increase `reconnect_max_attempts` to 10

### Connection established but commands not processed?
1. Check command format in config.json
2. Verify `INST_NAME` parameter is valid
3. Check that Inking Detection isn't in pause mode

### Want to see connection health?
Look for `[HEARTBEAT_CHECK]` messages in the log file - these appear every 10 seconds if connected.

---

## Under the Hood

### TCP Keepalive (OS Level)
- Windows automatically sends probe packets if connection is idle
- Detects if client machine crashed or powered off
- Takes ~45 seconds to detect (30s idle + 3×5s probes)

### Application Heartbeat (Inking Detection Level)
- App-level monitoring independent of OS
- Logs connection state every 10 seconds of inactivity
- Provides human-readable diagnostics

### Exponential Backoff
- Prevents overwhelming network during outages
- First retry: 2 seconds
- Subsequent retries: double the previous delay
- Gracefully gives up after 5 attempts (max 62 seconds)

---

## Testing Connection Stability

To test the new improvements:

1. **Normal operation**: Run as usual, should see no change
2. **Network interrupt**: Unplug ethernet (or disable WiFi)
   - Should see reconnect attempts in log
   - Plug back in within 30 seconds → auto-reconnect
3. **Mapper.NET crash**: Kill Mapper.NET process
   - Should see "CONNECTION_RESET" in log
   - Automatic reconnection attempt
   - Restart Mapper.NET → auto-reconnect

---

## Summary

Your Inking Detection system now:
- ✅ Detects dead connections within seconds
- ✅ Automatically recovers from temporary disconnects
- ✅ Provides clear diagnostics in logs
- ✅ Tolerates unreliable networks
- ✅ No manual restart needed for temporary issues
