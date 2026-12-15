import React from 'react';
import { v4 as uuid } from 'uuid';
import Canvas from './Canvas';
import { Field, Toggle, Inspector, Mixer, Notifications } from './Properties';
import { types, shapes, template, layer, track, effects, assetOptions } from './composition';
import './Editor.css';

const panes = ['Scène', 'Alle scènes', 'Media', 'Audio', 'Meldingen'];

export default function Editor({ state, restreamer, request, live, busy }) {
	const { program, cameras } = state;
	const ids = [...new Set([...program.slots.filter(Boolean), ...Object.keys(cameras)])];
	const liveDoc = () =>
		program.composition || {
			...template(Object.keys(shapes)[program.layout === 'full' ? 1 : 0], ids),
			border_color: program.border_color,
			border_width: program.border_width,
		};
	const [draft, set] = React.useState(() => ({ doc: liveDoc(), overlays: state.overlays, weather: state.weather || '' }));
	const [pane, tab] = React.useState(0);
	const [selected, select] = React.useState('');
	const [direct, mode] = React.useState(false);
	React.useEffect(() => {
		if (program.safe) mode(false);
	}, [program.safe]);
	const [scene, meta] = React.useState({ alias: '', name: '', chat_enabled: false });
	const [test, setTest] = React.useState();
	const [started, start] = React.useState(Date.now);
	const [message, tell] = React.useState('');
	const [uploading, upload] = React.useState(false);
	const history = React.useRef({ prev: [], next: [] });
	const { doc } = draft;
	const global = pane === 1;
	const layers = global ? draft.overlays : doc.layers;
	const current = layers.find((l) => l.id === selected);
	function update(patch, continuous = false) {
		if (!continuous) {
			history.current.prev = [...history.current.prev.slice(-49), draft];
			history.current.next = [];
		}
		set({ ...draft, ...patch });
	}
	function undo(reverse) {
		const h = history.current;
		const from = reverse ? h.next : h.prev;
		if (from.length) {
			(reverse ? h.prev : h.next).push(draft);
			set(from.pop());
		}
	}
	const edit = (patch) => update({ doc: { ...doc, ...patch } });
	function change(next, continuous = false) {
		if (global) return update({ overlays: next }, continuous);
		const main = next.some((l) => l.id === doc.main) ? doc.main : next.find((l) => l.kind === 'camera')?.id || '';
		const keys = new Set(next.map((l) => l.source));
		const tracks = doc.tracks.filter((t) => t.source === 'main' || keys.has(t.source));
		if (main && !doc.main && !tracks.some((t) => t.source === 'main')) tracks.push(track('main'));
		for (const l of next) {
			if (state.assets[l.source]?.audio && !tracks.some((t) => t.source === l.source) && !doc.layers.some((p) => p.source === l.source))
				tracks.push(track(l.source));
		}
		update({ doc: { ...doc, layers: next, main, tracks } }, continuous);
	}
	function modify(l, patch) {
		change(
			layers.map((i) => {
				if (i === l) return { ...l, ...patch };
				if (l.kind === 'camera' && i.kind === 'camera' && patch.source && patch.source === i.source) return { ...i, source: l.source };
				return i;
			}),
		);
	}
	function move(i, delta) {
		const next = [...layers];
		next.splice(i + delta, 0, ...next.splice(i, 1));
		change(next);
	}
	function add(kind, source = '') {
		if (!kind) return;
		const images = Object.keys(assetOptions(state, 'image'));
		if (kind === 'camera') source = ids.find((k) => !layers.some((l) => l.source === k)) || '';
		if (['image', 'video', 'audio', 'slides'].includes(kind)) {
			const key = kind === 'slides' ? images[0] : source || Object.keys(assetOptions(state, kind))[0];
			if (!key) {
				tell('Upload eerst een passend bestand bij Media.');
				return;
			}
			if (kind !== 'slides') source = key;
		}
		const l = layer(kind, {
			source,
			...(kind === 'slides' ? { slides: images.slice(0, 40) } : {}),
			...(['video', 'camera', 'image', 'slides'].includes(kind) ? { h: 0.5 } : {}),
		});
		change([...layers, l]);
		select(l.id);
		tab(global ? 1 : 0);
		tell('');
	}
	function load(doc, s = {}) {
		meta({ name: s.name || '', alias: s.alias || '', rename_from: s.alias || null, chat_enabled: !!s.chat_enabled });
		set({ ...draft, doc });
		select('');
		tab(0);
		start(Date.now());
		tell('');
		history.current = { prev: [], next: [] };
	}
	async function save() {
		if (state.scenes[scene.alias] && scene.rename_from !== scene.alias) {
			tell('Kies een vrije alias.');
			return;
		}
		const result = await request('PUT', '/scenes', { ...scene, composition: doc });
		if (result) {
			meta({ ...scene, rename_from: scene.alias });
			tell('Scène opgeslagen.');
		}
	}
	async function take(cut = false, composition = doc) {
		const result = await request('POST', '/program/take', cut ? { ...composition, transition: { ...composition.transition, effect: 'cut' } } : composition);
		if (result) tell('Overgenomen in het programma. De HLS-speler heeft vertraging.');
	}
	function media(event) {
		const file = event.target.files?.[0];
		event.target.value = '';
		if (!file) return;
		if (file.size > 32 * 1024 * 1024) {
			tell('Kies een bestand tot 32 MB.');
			return;
		}
		upload(true);
		const reader = new FileReader();
		reader.onerror = () => {
			upload(false);
			tell('Kan bestand niet lezen.');
		};
		reader.onload = async () => {
			try {
				const result = await restreamer.StudioRequest('POST', '/assets', { name: file.name, data: reader.result.split(',')[1] });
				await request('GET', '/state');
				tell(result.asset_id ? 'Toegevoegd aan de bibliotheek.' : 'Upload mislukt.');
			} catch (e) {
				tell(e.message);
			} finally {
				upload(false);
			}
		};
		reader.readAsDataURL(file);
	}
	async function read(event) {
		const file = event.target.files?.[0];
		event.target.value = '';
		if (!file) return;
		try {
			if (file.size > 500000) throw Error('Bestand te groot');
			const imported = JSON.parse(await file.text());
			const result = await restreamer.StudioRequest('POST', '/scenes/validate', imported);
			load(result.composition);
			tell('Scène geladen als nieuw ontwerp.');
		} catch (e) {
			tell('Controleer het ontwerp en de gebruikte bronnen. ' + e.message);
		}
	}
	const keys = React.useRef();
	keys.current = (e) => {
		if (e.target.closest('input,select,textarea,button,[contenteditable]')) return;
		if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
			e.preventDefault();
			undo(e.shiftKey);
		}
		if (e.ctrlKey && e.key === 'Enter' && !busy) {
			e.preventDefault();
			take();
		}
		if (e.key === 'Escape') select('');
	};
	React.useEffect(() => {
		const key = (e) => keys.current(e);
		window.addEventListener('keydown', key);
		return () => window.removeEventListener('keydown', key);
	}, []);
	return (
		<div className="woody-editor">
			<div className="we-row we-scenes">
				<strong>Scènes</strong>
				{Object.values(state.scenes)
					.filter((s) => s.composition && s.layout !== 'safe')
					.map((s) => (
						<button
							key={s.alias}
							className={s.alias === scene.rename_from ? 'active' : ''}
							disabled={busy}
							onClick={() => {
								load(s.composition, s);
								if (direct && !program.safe) take(true, s.composition);
							}}
						>
							{s.name}
						</button>
					))}
				<button onClick={() => load(template('Leeg', []))}>+ Nieuwe scène</button>
				<button onClick={() => load(liveDoc())}>Kopieer programma</button>
				<Toggle
					label="Direct live bij scènekeuze"
					value={direct && !program.safe}
					onChange={(value) => {
						if (program.safe) tell('Neem eerst een scène live om het wachtbeeld vrij te geven.');
						else mode(value);
					}}
				/>
			</div>
			<div className="we-columns">
				<section>
					<div className="we-row">
						<h3>Voorbeeld</h3>
						<span>{scene.name || 'Nieuw ontwerp'}</span>
						<button onClick={() => start(Date.now())}>Herstart voorbeeld</button>
					</div>
					<Canvas {...{ draft, restreamer, test, started, layers, selected, select, change }} />
					<div className="we-row">
						<Field
							label="Overgang"
							options={effects}
							value={doc.transition.effect}
							onChange={(effect) => edit({ transition: { ...doc.transition, effect } })}
						/>
						<Field
							label="Duur (ms)"
							type="number"
							min={50}
							max={3000}
							value={doc.transition.ms}
							onChange={(ms) => edit({ transition: { ...doc.transition, ms } })}
						/>
						<button className="primary" disabled={busy} title="Ctrl + Enter" onClick={() => take()}>
							Neem live
						</button>
						<button disabled={busy} onClick={() => take(true)}>
							Directe cut
						</button>
					</div>
					<p>Neem live stuurt alleen de scène en de mix naar de hoofdstream. Algemene overlays hebben hun eigen knop.</p>
				</section>
				<div>{live}</div>
			</div>
			<div className="we-row we-privacy">
				<strong>Direct blokkeren</strong>
				{Object.entries(cameras).map(([id, c]) => (
					<button key={id} className={c.hidden ? 'danger' : ''} onClick={() => request('PUT', '/cameras/' + id + '/hidden', { hidden: !c.hidden })}>
						{c.hidden ? 'Vrijgeven · ' : 'Verberg + demp · '}
						{c.name}
					</button>
				))}
			</div>
			<div className="we-row we-tabs">
				{panes.map((title, i) => (
					<button
						className={i === pane ? 'active' : ''}
						key={title}
						onClick={() => {
							tab(i);
							select('');
						}}
					>
						{title}
					</button>
				))}
				<button disabled={!history.current.prev.length} onClick={() => undo(false)}>
					Ongedaan
				</button>
				<button disabled={!history.current.next.length} onClick={() => undo(true)}>
					Opnieuw
				</button>
			</div>
			{message && (
				<div className="we-note" role="status">
					{message}
					<button onClick={() => tell('')}>Sluiten</button>
				</div>
			)}
			{pane < 2 && (
				<div className="we-docks">
					<section>
						{global ? (
							<>
								<h3>Over alle scènes</h3>
								<p>Deze lagen verschijnen boven elke scène. Het algemene wachtbeeld onderdrukt ze.</p>
								<Field label="Weerbericht (handmatig)" value={draft.weather} onChange={(weather) => update({ weather })} />
								<button
									className="primary"
									onClick={async () => {
										if (await request('PUT', '/overlays', { overlays: draft.overlays, weather: draft.weather }))
											tell('Algemene overlays bijgewerkt.');
									}}
								>
									Overlays live bijwerken
								</button>
							</>
						) : (
							<>
								<h3>Scène opslaan</h3>
								<Field
									label="Naam"
									value={scene.name}
									onChange={(name) => {
										const slug = (text) =>
											text
												.toLowerCase()
												.replace(/[^a-z0-9]+/g, '-')
												.replace(/^[^a-z]+/, '')
												.slice(0, 32);
										meta({ ...scene, name, ...(!scene.rename_from && scene.alias === slug(scene.name) ? { alias: slug(name) } : {}) });
									}}
								/>
								<Field
									label="Alias voor chat"
									value={scene.alias}
									placeholder="bijv. overzicht"
									onChange={(alias) => meta({ ...scene, alias: alias.toLowerCase() })}
								/>
								<Toggle label="Toestaan via chat" value={scene.chat_enabled} onChange={(chat_enabled) => meta({ ...scene, chat_enabled })} />
								<Toggle label="Meldingen tonen" value={doc.alerts} onChange={(alerts) => edit({ alerts })} />
								<Toggle label="Automatische camerarotatie volgen" value={doc.rotate} onChange={(rotate) => edit({ rotate })} />
								<div className="we-row">
									<button
										className="primary"
										disabled={busy || !scene.name.trim() || !/^[a-z][a-z0-9-]{0,31}$/.test(scene.alias)}
										onClick={save}
									>
										Scène opslaan
									</button>
									<button onClick={() => meta({ alias: '', name: scene.name + ' kopie', chat_enabled: false })}>Dupliceren</button>
									{scene.rename_from && (
										<button
											onClick={async () => {
												if (await request('DELETE', '/scenes/' + scene.rename_from)) meta({ ...scene, rename_from: null });
											}}
										>
											Wis opgeslagen scène
										</button>
									)}
								</div>
								<div className="we-row">
									<a
										href={'data:application/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(doc))}
										download={(scene.alias || 'scene') + '.json'}
									>
										Exporteer
									</a>
									<label className="we-file">
										Importeer
										<input type="file" accept=".json" onChange={read} />
									</label>
								</div>
							</>
						)}
					</section>
					<section>
						<h3>Lagen · bovenste ligt vooraan</h3>
						{!global && (
							<Field
								label="Vervang door sjabloon"
								options={{ '': 'Kies indeling', ...Object.fromEntries(Object.keys(shapes).map((k) => [k, k])) }}
								value=""
								onChange={(v) => v && update({ doc: template(v, ids) })}
							/>
						)}
						<Field
							label="Laag toevoegen"
							options={{
								'': '+ Kies bron',
								...Object.fromEntries(
									Object.entries(types).filter(([k]) =>
										global
											? !['camera', 'video', 'audio'].includes(k)
											: k !== 'camera' || layers.filter((l) => l.kind === 'camera').length < 6,
									),
								),
							}}
							value=""
							onChange={(v) => add(v)}
						/>
						<div className="we-list">
							{layers
								.map((l, i) => (
									<div className="we-layer" key={l.id}>
										<button className={l.id === selected ? 'active' : ''} onClick={() => select(l.id)}>
											{l.locked ? '▣ ' : ''}
											{l.name || state.cameras[l.source]?.name || state.assets[l.source]?.name || types[l.kind]}
										</button>
										<button disabled={l.locked} onClick={() => modify(l, { visible: !l.visible })}>
											{l.visible ? 'Verberg' : 'Toon'}
										</button>
										<button title="Naar voren" disabled={l.locked || i === layers.length - 1} onClick={() => move(i, 1)}>
											↑
										</button>
										<button title="Naar achteren" disabled={l.locked || i === 0} onClick={() => move(i, -1)}>
											↓
										</button>
										<button title="Verwijder laag" disabled={l.locked} onClick={() => change(layers.filter((x) => x !== l))}>
											×
										</button>
									</div>
								))
								.reverse()}
						</div>
						{current && current.kind !== 'camera' && (
							<button onClick={() => change([...layers, { ...current, id: uuid(), locked: false }])}>Laag kopiëren</button>
						)}
						{!global && (
							<div className="we-row">
								<Field label="Kaderkleur" type="color" value={doc.border_color} onChange={(border_color) => edit({ border_color })} />
								<Field
									label="Rand (px)"
									type="number"
									min="0"
									max="12"
									value={doc.border_width}
									onChange={(border_width) => edit({ border_width })}
								/>
							</div>
						)}
					</section>
					<section>
						<Inspector l={current} set={(patch) => modify(current, patch)} {...{ state, doc, edit }} />
					</section>
				</div>
			)}
			{pane === 2 && (
				<section>
					<h3>Mediabibliotheek</h3>
					<p>PNG, JPEG, WebP, MP4, WebM, MP3, WAV of AAC · maximaal 32 MB en 5 minuten. Netwerkcamera’s koppel je onder Camera’s.</p>
					<input type="file" disabled={uploading} accept=".png,.jpg,.jpeg,.webp,.mp4,.webm,.mp3,.wav,.aac" onChange={media} />
					{uploading && <span>Bestand verwerken…</span>}
					{Object.entries(state.assets).map(([id, a]) => (
						<div key={id} className="we-row">
							<strong>{a.name}</strong> {types[a.kind]}
							<button onClick={() => add(a.kind, id)}>In scène plaatsen</button>
							<button onClick={() => request('DELETE', '/assets/' + id)}>Wis bestand</button>
						</div>
					))}
				</section>
			)}
			{pane === 3 && <Mixer {...{ state, doc, edit, request }} />}
			<div hidden={pane !== 4}>
				<Notifications {...{ state, request, setTest }} />
			</div>
		</div>
	);
}
