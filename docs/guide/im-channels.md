# IM Channels

Harbor connects to domestic IM platforms so tasks can be started and answered from chat. Channels auto-start when enabled in `config.yaml` — no public IP or callback URL is required.

Supported providers:

| Channel | Transport | Notes |
|---------|-----------|-------|
| Feishu / Lark | WebSocket | Streaming cards, attachments |
| DingTalk | Stream Push (WebSocket) | Attachments |
| WeChat | Tencent iLink (long-polling) | QR login bootstrap supported |
| WeCom | WebSocket | Streaming cards, attachments |
| QQ | WebSocket | Text-only C2C and group @mentions |
| GitHub | Signed webhook | Repository event triggers |

## Configure `config.yaml`

```yaml
channels:
  langgraph_url: http://localhost:8001/api
  gateway_url: http://localhost:8001
  inbound_queue_maxsize: 1000
  max_concurrency: 5
  shutdown_grace_period_seconds: 3

  feishu:
    enabled: true
    app_id: $FEISHU_APP_ID
    app_secret: $FEISHU_APP_SECRET

  dingtalk:
    enabled: true
    client_id: $DINGTALK_CLIENT_ID
    client_secret: $DINGTALK_CLIENT_SECRET

  wecom:
    enabled: true
    bot_id: $WECOM_BOT_ID
    bot_secret: $WECOM_BOT_SECRET

  qq:
    enabled: true
    app_id: $QQ_APP_ID
    client_secret: $QQ_CLIENT_SECRET
    # QQ OpenIDs, not QQ account numbers; empty allows all.
    allowed_users: []

  wechat:
    enabled: false
    bot_token: $WECHAT_BOT_TOKEN
    qrcode_login_enabled: true
    allowed_users: []
    polling_timeout: 35
    polling_retry_delay: 5
    qrcode_poll_interval: 2
    qrcode_poll_timeout: 180
    state_dir: ./.harbor/wechat/state
```

Each channel supports `allowed_users` and optional `session` overrides (for example a different assistant or `thinking_enabled` per user).

## Browser-managed connections

When `channel_connections.enabled` is true, users can connect supported providers from **Settings → Channels** without editing `config.yaml`:

```yaml
channel_connections:
  enabled: true
  feishu:
    enabled: true
  wecom:
    enabled: true
  qq:
    enabled: true
```

Runtime credentials are stored encrypted and shared across Gateway replicas. See [IM Channel Connections](../../backend/docs/IM_CHANNEL_CONNECTIONS.md) for the bind flow, security notes, and leader-lease behavior.

## Operational notes

- Invalid UTF-8 in `channels/store.json` logs a warning and starts with an empty store for the memory backend; SQL migration skips the malformed file so channels can still start.
- File replies explain when a channel cannot send attachments; unsent files remain in the Harbor conversation.
- Inbound attachments use distinct filenames so concurrent uploads do not overwrite existing conversation files.
- Channel runtime-config and WeChat auth-state writes are atomic and preserve the original save error if staging cleanup fails.
