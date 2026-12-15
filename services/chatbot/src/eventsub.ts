import type { RefreshingAuthProvider } from '@twurple/auth';
import type { StudioApi } from './common.ts';

type Envelope = {
  metadata: { message_id: string; message_timestamp: string; message_type: string; subscription_type: string };
  payload: {
    session?: { id: string; reconnect_url?: string; keepalive_timeout_seconds: number };
    event?: {
      user_name?: string;
      from_broadcaster_user_name?: string;
      is_anonymous?: boolean;
      is_gift?: boolean;
      total?: number;
      bits?: number;
      viewers?: number;
    };
  };
};
const kinds: Record<string, string> = {
  'channel.follow': 'follow',
  'channel.subscribe': 'subscribe',
  'channel.subscription.gift': 'gift',
  'channel.cheer': 'bits',
  'channel.raid': 'raid',
};

export function twitchAlert({ metadata: m, payload }: Envelope) {
  const kind = kinds[m.subscription_type];
  const e = payload.event;
  if (!kind || !e || (kind === 'subscribe' && e.is_gift)) return null;
  return {
    platform: 'twitch',
    kind,
    id: m.message_id,
    timestamp: Date.parse(m.message_timestamp) / 1000,
    name: e.is_anonymous ? 'Anoniem' : e.user_name || e.from_broadcaster_user_name || 'Anoniem',
    count: e.total ?? e.bits ?? e.viewers ?? 1,
    amount: e.bits ? String(e.bits) : '',
  };
}

// EventSub WebSockets use outbound connections and the broadcaster's user token.
export class EventSub {
  private socket?: WebSocket;
  private pending?: WebSocket;
  private deadline = 0;
  private interval = 15000;
  private retry = 0;
  ready = false;
  failed = false;
  constructor(
    private api: StudioApi,
    private provider: RefreshingAuthProvider,
    private user: string,
    private clientId: string,
    private channel: string,
  ) {}
  sync() {
    if (this.socket && Date.now() > this.deadline) this.fail();
    if (!this.socket && Date.now() >= this.retry) this.connect();
  }
  stop() {
    const current = this.socket,
      pending = this.pending;
    this.socket = this.pending = undefined;
    this.ready = false;
    current?.close();
    pending?.close();
  }
  private fail() {
    this.failed = true;
    this.retry = Date.now() + 30000;
    this.stop();
  }
  private connect(redirect?: string) {
    const socket = new WebSocket(redirect || 'wss://eventsub.wss.twitch.tv/ws');
    if (redirect) this.pending = socket;
    else this.socket = socket;
    this.deadline = Date.now() + 20000;
    socket.onclose = socket.onerror = () => {
      if (this.socket === socket || this.pending === socket) this.fail();
    };
    socket.onmessage = async (frame) => {
      if (this.socket !== socket && this.pending !== socket) return;
      try {
        const msg = JSON.parse(String(frame.data)) as Envelope;
        const session = msg.payload.session;
        this.deadline = Date.now() + this.interval;
        switch (msg.metadata.message_type) {
          case 'session_welcome': {
            if (!session) throw Error();
            this.interval = (session.keepalive_timeout_seconds || 10) * 1000 + 5000;
            if (redirect) {
              const old = this.socket;
              this.socket = socket;
              this.pending = undefined;
              old?.close();
            } else await this.subscribe(session.id);
            if (this.socket === socket) {
              this.ready = true;
              this.failed = false;
            }
            break;
          }
          case 'session_reconnect':
            if (!session?.reconnect_url || !session.reconnect_url.startsWith('wss://')) throw Error();
            this.connect(session.reconnect_url);
            break;
          case 'revocation':
            this.fail();
            break;
          case 'notification': {
            const body = twitchAlert(msg);
            if (body) await this.api.call('/event', body);
            break;
          }
        }
      } catch {
        if (this.socket === socket || this.pending === socket) this.fail();
      }
    };
  }
  private async subscribe(session_id: string) {
    const token = await this.provider.getAccessTokenForUser(this.user);
    if (!token) throw Error();
    const headers = {
      'Client-Id': this.clientId,
      Authorization: 'Bearer ' + token.accessToken,
      'Content-Type': 'application/json',
    };
    const user = await fetch('https://api.twitch.tv/helix/users', { headers, signal: AbortSignal.timeout(6000) });
    const info = (await user.json()) as { data: { login: string }[] };
    if (!user.ok || info.data[0]?.login !== this.channel) throw Error();
    await Promise.all(
      Object.keys(kinds).map(async (type) => {
        const follow = type === 'channel.follow';
        const condition =
          type === 'channel.raid'
            ? { to_broadcaster_user_id: this.user }
            : { broadcaster_user_id: this.user, ...(follow ? { moderator_user_id: this.user } : {}) };
        const response = await fetch('https://api.twitch.tv/helix/eventsub/subscriptions', {
          method: 'POST',
          headers,
          signal: AbortSignal.timeout(8000),
          body: JSON.stringify({
            type,
            version: follow ? '2' : '1',
            condition,
            transport: { method: 'websocket', session_id },
          }),
        });
        if (!response.ok) throw Error();
      }),
    );
  }
}
