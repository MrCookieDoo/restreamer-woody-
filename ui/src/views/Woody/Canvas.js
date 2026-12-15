import React from 'react';
import { arrange, types } from './composition';

function Frames({ restreamer, draft, test, started }) {
	const params = React.useRef();
	params.current = { draft, test, started };
	const [image, setImage] = React.useState('');
	const [message, setMessage] = React.useState('Voorbeeld laden…');
	React.useEffect(() => {
		let stopped = false,
			timer;
		async function render() {
			const { draft, test, started } = params.current;
			const age = (Date.now() - test?.at) / 1000;
			const start = Date.now();
			if (!document.hidden) {
				try {
					const result = await restreamer.StudioRequest('POST', '/preview', {
						composition: draft.doc,
						overlays: draft.overlays,
						weather: draft.weather,
						elapsed: Math.max(0, (start - started) / 1000),
						...(test && age >= 0 && age < test.style.seconds ? { test: test.style, alert_age: age } : {}),
					});
					if (!stopped && draft === params.current.draft) {
						setImage(result.image);
						setMessage('');
					}
				} catch (e) {
					if (!stopped) {
						setMessage(e.message);
						setImage('');
					}
				}
			}
			if (!stopped) timer = setTimeout(render, Math.max(30, 150 - (Date.now() - start)));
		}
		render();
		return () => {
			stopped = true;
			clearTimeout(timer);
		};
	}, [restreamer]);
	return (
		<>
			{image && <img alt="Scènevoorbeeld" src={image} draggable={false} />}
			{message && <span className="we-status">{message}</span>}
		</>
	);
}

export default function Canvas({ draft, restreamer, test, started, layers, select, selected, change }) {
	const drag = React.useRef();
	const board = React.useRef();
	const begin = (e, l, resize) => {
		e.stopPropagation();
		if (l.locked) return;
		select(l.id);
		e.currentTarget.setPointerCapture(e.pointerId);
		drag.current = { x: e.clientX, y: e.clientY, l, resize, layers, dirty: false };
	};
	const move = (e) => {
		const d = drag.current;
		if (!d) return;
		const box = board.current.getBoundingClientRect();
		const next = arrange(d.layers, d.l, (e.clientX - d.x) / box.width, (e.clientY - d.y) / box.height, d.resize);
		change(next, d.dirty);
		d.dirty = true;
	};
	return (
		<div ref={board} className="we-screen" onPointerMove={move} onLostPointerCapture={() => (drag.current = null)} onPointerDown={() => select('')}>
			<Frames {...{ draft, restreamer, test, started }} />
			{layers.map(
				(l) =>
					l.visible &&
					l.kind !== 'audio' &&
					!l.locked && (
						<div
							key={l.id}
							title={l.name || types[l.kind]}
							className={'we-frame ' + (selected === l.id ? 'chosen' : '')}
							style={{ left: l.x * 100 + '%', top: l.y * 100 + '%', width: l.w * 100 + '%', height: l.h * 100 + '%' }}
							onPointerDown={(e) => begin(e, l, false)}
						>
							{selected === l.id && <i onPointerDown={(e) => begin(e, l, true)} />}
						</div>
					),
			)}
		</div>
	);
}
