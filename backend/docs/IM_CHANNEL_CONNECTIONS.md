# IM Channel Connections

Harbor supports user-owned IM channel bindings for **Feishu/Lark, DingTalk, WeChat, WeCom, and QQ**. The feature reuses the existing `channels.*` runtime configuration, so local and private deployments need no public IP or provider callback URL.

## Configuration

```yaml
channel_connections:
  enabled: true
  require_bound_identity: true
  notification_locale: zh-CN
  feishu:
    enabled: true
  dingtalk:
    enabled: true
  wechat:
    enabled: true
  wecom:
    enabled: true
  qq:
    enabled: true
```

Provider status is computed from the host catalog: disabled providers are reported as `enabled: false`, while enabled providers become connectable from the sidebar and **Settings → Channels**.

## Bind flow

1. A signed-in user chooses **Connect** for a provider. The Gateway mints a short-lived, single-use bind code and shows the `/connect <code>` command in the browser.
2. The user sends `/connect <code>` to the bot from the target chat. The provider worker consumes the code before applying `allowed_users`, so a new user can complete their first bind.
3. The binding is saved to the shared connection repository. Incoming messages then resolve to the bound Harbor account and run with that user's permissions.

Connect codes are single-use and expire after 600 seconds. A failed save rolls back code consumption so the user can retry.

## Runtime credentials across replicas

Credentials entered in the UI are persisted in `channel_runtime_configs` encrypted with `HARBOR_CREDENTIALS_KEY`. Gateway replicas share this table:

- A save on one replica is immediately visible to the provider list on other replicas.
- When `channels.leader_lease` is enabled, only the lease holder starts each provider transport. The holder notices the version change on its next supervision round and restarts with the new credentials.
- A disconnect on any replica stops the holder on its next round and is not revived by cached credentials.

When the leader lease is disabled, each Gateway replica runs its own transports. Use a single instance in that mode to avoid duplicate replies.

## Security notes

- Bind codes are stored hashed and consumed atomically with the connection row.
- Secret credential fields are masked in API responses (`********`); non-secret identifiers such as Feishu `app_id` remain visible.
- `require_bound_identity` (default `true`) rejects inbound messages from chats without a bound account when connections are enabled.
