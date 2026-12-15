import { test } from 'node:test';
import assert from 'node:assert/strict';
import { twitchAlert } from '../src/eventsub.ts';
import { youtubeAlert } from '../src/youtube.ts';

test('EventSub keeps delivery IDs and avoids duplicate gift recipients', () => {
  const metadata = {
    message_id: 'abc',
    message_type: 'notification',
    message_timestamp: '2025-01-01T00:00:00Z',
    subscription_type: 'channel.follow',
  };
  assert.deepEqual(twitchAlert({ metadata, payload: { event: { user_name: 'Woody' } } }), {
    platform: 'twitch',
    id: 'abc',
    kind: 'follow',
    timestamp: 1735689600,
    name: 'Woody',
    count: 1,
    amount: '',
  });
  assert.equal(
    twitchAlert({
      metadata: { ...metadata, subscription_type: 'channel.subscribe' },
      payload: { event: { is_gift: true } },
    }),
    null,
  );
  assert.equal(
    twitchAlert({
      metadata: { ...metadata, subscription_type: 'channel.raid' },
      payload: { event: { viewers: 75 } },
    })?.count,
    75,
  );
});

test('YouTube identifies Super Chats on the selected broadcast without replaying history', () => {
  const item = {
    id: 'super',
    snippet: { publishedAt: '2025-01-01T00:00:00Z', superChatDetails: { amountDisplayString: '€ 5' } },
    authorDetails: { displayName: 'Woody' },
  };
  assert.equal(youtubeAlert(item, 'main', 1735689600001), null);
  const body = youtubeAlert(item, 'main', 1735689599000);
  assert.equal(body?.broadcast, 'main');
  assert.equal(body?.amount, '€ 5');
  assert.equal(body?.kind, 'superchat');
  assert.equal(
    youtubeAlert(
      {
        ...item,
        snippet: { publishedAt: item.snippet.publishedAt, membershipGiftingDetails: { giftMembershipsCount: 3 } },
      },
      'main',
      0,
    )?.count,
    3,
  );
});
