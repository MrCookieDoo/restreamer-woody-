import { v4 as uuid } from 'uuid';

export const types = {
	camera: 'Camera',
	image: 'Afbeelding',
	video: 'Video',
	audio: 'Muziek',
	slides: 'Diavoorstelling',
	color: 'Kleurvlak',
	text: 'Tekst',
	clock: 'Datum en tijd',
	ticker: 'Lichtkrant',
	countdown: 'Aftellen',
	latest: 'Laatste volger',
	goal: 'Doel',
	weather: 'Weer',
};
export const shapes = {
	'1 groot en 5 klein': [
		[1, 0, 2, 2],
		[0, 0, 1, 1],
		[0, 1, 1, 1],
		[0, 2, 1, 1],
		[1, 2, 1, 1],
		[2, 2, 1, 1],
	],
	'Vol beeld': [[0, 0, 3, 3]],
	'Naast elkaar': [
		[0, 0.75, 1.5, 1.5],
		[1.5, 0.75, 1.5, 1.5],
	],
	'2 × 2': Array.from({ length: 4 }, (_, i) => [(i % 2) * 1.5, Math.floor(i / 2) * 1.5, 1.5, 1.5]),
	'3 × 2': Array.from({ length: 6 }, (_, i) => [i % 3, 0.5 + Math.floor(i / 3), 1, 1]),
	'Beeld in beeld': [
		[0, 0, 3, 3],
		[1.95, 1.95, 0.95, 0.95],
	],
	Pauze: [],
	Leeg: [],
};
export const effects = { cut: 'Direct', fade: 'Vervagen', black: 'Via zwart', horizontal: 'Veeg horizontaal', vertical: 'Veeg verticaal' };
export const animations = { none: 'Geen', fade: 'Vervagen', slide: 'Inschuiven' };
export const assetOptions = (state, kind) =>
	Object.fromEntries(
		Object.entries(state.assets)
			.filter(([, a]) => a.kind === kind)
			.map(([k, a]) => [k, a.name]),
	);
export function layer(kind, extra = {}) {
	return {
		id: uuid(),
		kind,
		source: '',
		name: '',
		x: 0.1,
		y: 0.1,
		w: 0.5,
		h: 0.14,
		crop: [0, 0, 0, 0],
		opacity: 1,
		visible: true,
		locked: false,
		group: '',
		fit: 'contain',
		color: '#ffffff',
		background: '#151b22',
		transparent: true,
		font: 'Sans',
		size: 44,
		text: kind === 'text' || kind === 'ticker' ? 'Woody' : kind === 'clock' ? '%d-%m-%Y  %H:%M:%S' : '',
		animation: 'none',
		label: kind === 'camera',
		loop: true,
		target: 100,
		start: 0,
		interval: kind === 'countdown' ? 60 : 8,
		slides: [],
		category: 'follow',
		...extra,
	};
}
export function template(name, ids) {
	const layers = shapes[name].map(([x, y, w, h], i) => layer('camera', { source: ids[i] || '', x: x / 3, y: y / 3, w: w / 3, h: h / 3 }));
	if (name === 'Pauze')
		layers.push(
			layer('color', { x: 0, y: 0, w: 1, h: 1, color: '#112536' }),
			layer('text', { text: 'We zijn zo terug', x: 0.1, y: 0.4, w: 0.8, h: 0.2, size: 76 }),
		);
	return {
		layers,
		main: layers[0]?.kind === 'camera' ? layers[0].id : '',
		tracks: layers[0]?.kind === 'camera' ? [track('main')] : [],
		transition: { effect: 'fade', ms: 500 },
		border_color: '#85532d',
		border_width: 0,
		alerts: name !== 'Pauze',
		rotate: false,
	};
}
export function track(source) {
	return { source, mute: false, gain: 1, delay: 0, duck: false };
}
export function arrange(layers, selected, dx, dy, resize) {
	const members = layers.filter((l) => !l.locked && (l.id === selected.id || (!resize && l.group && l.group === selected.group)));
	const clamp = (v, min, max) => Math.max(min, Math.min(v, max));
	if (!resize && members.length) {
		dx = clamp(dx, -Math.min(...members.map((l) => l.x)), 1 - Math.max(...members.map((l) => l.x + l.w)));
		dy = clamp(dy, -Math.min(...members.map((l) => l.y)), 1 - Math.max(...members.map((l) => l.y + l.h)));
	}
	return layers.map((l) =>
		!members.includes(l)
			? l
			: resize
				? { ...l, w: clamp(l.w + dx, 0.005, 1 - l.x), h: clamp(l.h + dy, 0.005, 1 - l.y) }
				: { ...l, x: Math.max(0, l.x + dx), y: Math.max(0, l.y + dy) },
	);
}
