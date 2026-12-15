import { OAuth2Client } from 'google-auth-library';
import type { Credentials } from 'google-auth-library';
import { youtube_v3 } from 'googleapis/build/src/apis/youtube/v3.js';
import { dispatch, readToken, saveToken, StudioApi, youtubeRole } from './common.ts';
import type { Config } from './common.ts';

export function youtubeAlert(item: youtube_v3.Schema$LiveChatMessage, broadcast: string, connectedAt: number) {
  const s = item.snippet;
  const when = Date.parse(s?.publishedAt || '');
  if (!item.id || !s || !Number.isFinite(when) || when < connectedAt) return null;
  const kind = s.superChatDetails
    ? 'superchat'
    : s.superStickerDetails
      ? 'sticker'
      : s.newSponsorDetails
        ? 'subscribe'
        : s.memberMilestoneChatDetails
          ? 'milestone'
          : s.membershipGiftingDetails
            ? 'gift'
            : null;
  if (!kind) return null;
  return {
    platform: 'youtube',
    kind,
    broadcast,
    id: item.id,
    timestamp: when / 1000,
    name: item.authorDetails?.displayName || 'Anoniem',
    amount: s.superChatDetails?.amountDisplayString || s.superStickerDetails?.amountDisplayString || '',
    count: s.membershipGiftingDetails?.giftMembershipsCount ?? s.memberMilestoneChatDetails?.memberMonth ?? 1,
  };
}

export class YouTubeAdapter {
  private broadcast = '';
  private nextSubscribers = 0;
  private baseline: Set<string> | null = null;
  private subscriberError = false;
  private alerts = false;
  private async subscribers() {
    if (!this.client || Date.now() < this.nextSubscribers) return;
    this.nextSubscribers = Date.now() + 120000;
    try {
      if (!this.baseline) {
        const owner = await this.client.channels.list({ mine: true, part: ['id'] });
        if (!owner.data.items?.some((c) => c.id === this.channel)) throw Error();
      }
      const response = await this.client.subscriptions.list({
        myRecentSubscribers: true,
        part: ['snippet', 'subscriberSnippet'],
        maxResults: 50,
      });
      const rows = response.data.items || [];
      const previous = this.baseline;
      this.baseline = new Set(rows.map((r) => r.id || ''));
      this.subscriberError = false;
      if (!previous) return;
      const fresh = [];
      for (const row of rows) {
        if (!row.id || previous.has(row.id)) break;
        fresh.push(row);
      }
      for (const row of fresh.reverse()) {
        await this.api.call('/event', {
          platform: 'youtube',
          kind: 'follow',
          id: 'sub-' + row.id,
          name: row.subscriberSnippet?.title || row.snippet?.channelTitle || 'Abonnee',
          timestamp: Date.now() / 1000,
        });
      }
    } catch {
      this.subscriberError = true;
      this.nextSubscribers = Date.now() + 600000;
    }
  }
  private client: youtube_v3.Youtube | null = null;
  private chatId = '';
  private pageToken: string | undefined;
  private connectedAt = 0;
  private nextPoll = 0;
  private nextDiscovery = 0;
  private channel = '';
  constructor(
    private api: StudioApi,
    private tokenPath = '/data/youtube.json',
  ) {}

  async sync(config: Config) {
    if ((!config.enabled && !config.alerts_enabled) || !config.youtube_channel) {
      this.stop();
      await this.api.status('youtube', 'disabled');
      return;
    }
    if (
      config.youtube_channel !== this.channel ||
      config.youtube_broadcast !== this.broadcast ||
      this.alerts !== config.alerts_enabled
    ) {
      this.stop();
      this.channel = config.youtube_channel;
      this.broadcast = config.youtube_broadcast;
      this.alerts = config.alerts_enabled;
    }
    if (Date.now() < this.nextPoll) return;
    try {
      if (!this.client) {
        const tokens = await readToken<Credentials>(this.tokenPath);
        if (!tokens || !process.env.YOUTUBE_CLIENT_ID || !process.env.YOUTUBE_CLIENT_SECRET) {
          this.nextPoll = Date.now() + 30000;
          await this.api.status('youtube', 'waiting', 'account-not-linked');
          return;
        }
        const auth = new OAuth2Client(process.env.YOUTUBE_CLIENT_ID, process.env.YOUTUBE_CLIENT_SECRET);
        auth.setCredentials(tokens);
        auth.on('tokens', (updated) => {
          Object.assign(tokens, updated);
          saveToken(this.tokenPath, tokens).catch(() =>
            this.api.status('youtube', 'error', 'token-save-failed').catch(() => {}),
          );
        });
        this.client = new youtube_v3.Youtube({ auth });
      }
      if (this.alerts) await this.subscribers();
      if (!this.broadcast) {
        this.nextPoll = Date.now() + 30000;
        await this.api.status(
          'youtube',
          'waiting',
          this.subscriberError ? 'subscribers-unavailable' : 'select-main-broadcast',
        );
        return;
      }
      if (!this.chatId) {
        if (Date.now() < this.nextDiscovery) return;
        this.nextDiscovery = Date.now() + 60000;
        const active = await this.client.liveBroadcasts.list({ part: ['snippet', 'status'], id: [this.broadcast] });
        const broadcast = active.data.items?.find(
          (item) =>
            item.id === this.broadcast &&
            item.status?.lifeCycleStatus === 'live' &&
            item.snippet?.channelId === config.youtube_channel,
        );
        this.chatId = broadcast?.snippet?.liveChatId || '';
        if (this.alerts) await this.subscribers();
        if (!this.broadcast) {
          this.nextPoll = Date.now() + 30000;
          await this.api.status(
            'youtube',
            'waiting',
            this.subscriberError ? 'subscribers-unavailable' : 'select-main-broadcast',
          );
          return;
        }
        if (!this.chatId) {
          await this.api.status('youtube', 'waiting', 'no-active-livechat');
          return;
        }
        this.connectedAt = Date.now();
        this.pageToken = undefined;
      }
      const response = await this.client.liveChatMessages.list({
        liveChatId: this.chatId,
        part: ['snippet', 'authorDetails'],
        pageToken: this.pageToken,
        maxResults: 200,
      });
      this.pageToken = response.data.nextPageToken || undefined;
      this.nextPoll = Date.now() + Math.max(1000, response.data.pollingIntervalMillis || 5000);
      for (const item of response.data.items || []) {
        if (this.alerts) {
          const event = youtubeAlert(item, this.broadcast, this.connectedAt);
          if (event) await this.api.call('/event', event);
        }
        if (!config.enabled) continue;
        const text = item.snippet?.textMessageDetails?.messageText;
        if (!text || !item.id || !item.authorDetails?.channelId) continue;
        const result = await dispatch(
          this.api,
          {
            platform: 'youtube',
            message_id: item.id,
            user_id: item.authorDetails.channelId,
            role: youtubeRole(item.authorDetails),
            text,
            timestamp: Date.parse(item.snippet?.publishedAt || '') / 1000,
          },
          this.connectedAt,
        );
        if (result?.accepted && !result.simulated) {
          await this.client.liveChatMessages.insert({
            part: ['snippet'],
            requestBody: {
              snippet: {
                liveChatId: this.chatId,
                type: 'textMessageEvent',
                textMessageDetails: { messageText: result.reply.slice(0, 190) },
              },
            },
          });
        }
      }
      await this.api.status('youtube', 'connected', this.subscriberError ? 'subscribers-unavailable' : '');
    } catch (error) {
      const reason = (error as { response?: { data?: { error?: { errors?: { reason?: string }[] } } } }).response
        ?.data?.error?.errors?.[0]?.reason;
      const quota = reason === 'quotaExceeded' || reason === 'dailyLimitExceeded';
      if (reason === 'liveChatEnded' || reason === 'liveChatDisabled') {
        this.chatId = '';
        this.pageToken = undefined;
      }
      this.nextPoll = Date.now() + (quota ? 600000 : 60000);
      await this.api.status('youtube', 'error', quota ? 'quota-exceeded' : 'livechat-unavailable');
    }
  }

  stop() {
    this.client = null;
    this.baseline = null;
    this.nextSubscribers = 0;
    this.subscriberError = false;
    this.chatId = '';
    this.pageToken = undefined;
    this.nextPoll = this.nextDiscovery = 0;
  }
}
