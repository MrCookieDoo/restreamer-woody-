import React from 'react';
import { assetOptions, types, animations, track } from './composition';

export function Field({ label, value, onChange, options, type = 'text', ...props }) {
	const common = { value, onChange: (e) => onChange(type === 'number' || type === 'range' ? Number(e.target.value) : e.target.value), ...props };
	return (
		<label>
			{label}
			{options ? (
				<select {...common}>
					{Object.entries(options).map(([v, name]) => (
						<option key={v} value={v}>
							{name}
						</option>
					))}
				</select>
			) : (
				<input type={type} {...common} />
			)}
		</label>
	);
}
export function Toggle({ label, value, onChange }) {
	return (
		<label className="we-check">
			<input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
			{label}
		</label>
	);
}
function fields(item, set) {
	return (key, label, type = 'text', props = {}) => (
		<Field key={key} label={label} value={item[key]} type={type} onChange={(v) => set({ [key]: v })} {...props} />
	);
}
function position(item, set) {
	return ['x', 'y', 'w', 'h'].map((k, i) => (
		<Field
			key={k}
			label={['Links %', 'Boven %', 'Breedte %', 'Hoogte %'][i]}
			type="number"
			step=".1"
			value={+(item[k] * 100).toFixed(2)}
			onChange={(v) => set({ [k]: Math.max(i < 2 ? 0 : 0.005, Math.min(v / 100, 1 - item[['w', 'h', 'x', 'y'][i]])) })}
		/>
	));
}

export function Inspector({ l, set, state, doc, edit }) {
	if (!l) return <p>Selecteer een laag in de lijst of klik op het voorbeeld. Sleep de hoek om het formaat aan te passen.</p>;
	const field = fields(l, set);
	const kind = l.kind;
	const media = ['camera', 'image', 'audio', 'video', 'slides'].includes(kind);
	return (
		<>
			<div className="we-row">
				<strong>{types[kind]}</strong>
				<Toggle label="Vergrendeld" value={l.locked} onChange={(locked) => set({ locked })} />
			</div>
			<fieldset disabled={l.locked}>
				{field('name', 'Laagnaam')}
				{field('group', 'Groep om samen te slepen')}
				{kind === 'camera' && (
					<>
						{field('source', 'Kanaal', 'text', {
							options: {
								'': 'Wachtbeeld',
								...Object.fromEntries(Object.entries(state.cameras).map(([k, c]) => [k, c.name + (c.hidden ? ' · geblokkeerd' : '')])),
							},
						})}
						<Toggle label="Naam tonen" value={l.label} onChange={(label) => set({ label })} />
						<button className={doc.main === l.id ? 'active' : ''} onClick={() => edit({ main: l.id })}>
							{doc.main === l.id ? 'Hoofdcamera' : 'Maak hoofdcamera'}
						</button>
					</>
				)}
				{['image', 'video', 'audio'].includes(kind) && field('source', 'Bestand', 'text', { options: assetOptions(state, kind) })}
				{['audio', 'video'].includes(kind) && <Toggle label="Herhalen" value={l.loop} onChange={(loop) => set({ loop })} />}
				{kind === 'slides' && (
					<div>
						{Object.entries(assetOptions(state, 'image')).map(([id, name]) => (
							<Toggle
								key={id}
								label={name}
								value={l.slides.includes(id)}
								onChange={(v) => set({ slides: v ? [...l.slides, id] : l.slides.filter((i) => i !== id) })}
							/>
						))}
					</div>
				)}
				{!media && kind !== 'color' && (
					<>
						{field('text', kind === 'clock' ? 'Tijdformaat' : 'Tekst')}
						{field('font', 'Lettertype', 'text', { options: { Sans: 'Sans', Serif: 'Serif', SansMono: 'Mono' } })}
						{field('size', 'Lettergrootte', 'number', { min: 8, max: 240 })}
						<Toggle label="Transparant" value={l.transparent} onChange={(transparent) => set({ transparent })} />
						{!l.transparent && field('background', 'Achtergrond', 'color')}
					</>
				)}
				{!media && field('color', 'Kleur', 'color')}
				{['latest', 'goal'].includes(kind) && field('category', 'Gebeurtenis', 'text', { options: { follow: 'Volgers', subscribe: 'Leden' } })}
				{kind === 'goal' && (
					<>
						{field('start', 'Beginstand', 'number')}
						{field('target', 'Doel', 'number')}
					</>
				)}
				{['slides', 'ticker', 'countdown'].includes(kind) && field('interval', 'Seconden', 'number', { min: 1, max: 86400 })}
				{kind !== 'audio' && (
					<>
						{position(l, set)}
						{field('opacity', 'Dekking ' + Math.round(l.opacity * 100) + '%', 'range', { min: 0, max: 1, step: 0.01 })}
						{field('animation', 'Animatie', 'text', { options: animations })}
						{media && (
							<>
								{field('fit', 'Schaling', 'text', { options: { contain: 'Passend', cover: 'Vullend', stretch: 'Uitrekken' } })}
								{l.crop.map((n, i) => (
									<Field
										key={i}
										label={'Snij ' + ['links', 'boven', 'rechts', 'onder'][i] + ' %'}
										type="number"
										min={0}
										max={98}
										value={Math.round(n * 100)}
										onChange={(v) => set({ crop: l.crop.map((p, j) => (j === i ? v / 100 : p)) })}
									/>
								))}
							</>
						)}
					</>
				)}
			</fieldset>
		</>
	);
}

export function Mixer({ state, doc, edit, request }) {
	const choices = { main: 'Volg hoofdcamera' };
	for (const l of doc.layers) {
		if (l.source && (state.cameras[l.source] || state.assets[l.source]?.audio))
			choices[l.source] = state.cameras[l.source]?.name || state.assets[l.source]?.name;
	}
	const available = Object.fromEntries(Object.entries(choices).filter(([id]) => !doc.tracks.some((t) => t.source === id)));
	const live = state.program.composition;
	return (
		<div className="we-block">
			<h3>Audiomixer</h3>
			<p>De meters tonen het liveprogramma. Alleen zichtbare bronnen geven geluid. Een bron telt één keer mee.</p>
			{doc.tracks.map((t, i) => {
				const set = (patch) => edit({ tracks: doc.tracks.map((v, j) => (i === j ? { ...v, ...patch } : v)) });
				const f = fields(t, set);
				return (
					<div key={t.source} className="we-row">
						<strong>{choices[t.source] || 'Bron ontbreekt'}</strong>
						<meter min="0" max="1" value={state.engine.meters?.[t.source] || 0} />
						{f('gain', 'Volume ' + Math.round(100 * t.gain) + '%', 'range', { min: 0, max: 2, step: 0.01 })}
						{f('delay', 'Vertraging (ms)', 'number', { min: 0, max: 2000 })}
						<Toggle label="Dempen" value={t.mute} onChange={(mute) => set({ mute })} />
						<Toggle label="Zachter bij melding" value={t.duck} onChange={(duck) => set({ duck })} />
						<button onClick={() => edit({ tracks: doc.tracks.filter((v) => v !== t) })}>Verwijder spoor</button>
					</div>
				);
			})}
			<div className="we-row">
				<Field
					label="Spoor toevoegen"
					options={{ '': 'Kies bron', ...available }}
					value=""
					onChange={(v) => v && edit({ tracks: [...doc.tracks, track(v)] })}
				/>
				<button
					disabled={
						!live ||
						state.program.safe ||
						live.main !== doc.main ||
						live.layers.length !== doc.layers.length ||
						live.layers.some((l, i) => l.id !== doc.layers[i].id || l.source !== doc.layers[i].source || l.visible !== doc.layers[i].visible)
					}
					onClick={() => request('PUT', '/program/mix', { take_id: state.program.take_id, tracks: doc.tracks })}
				>
					Mix live bijwerken
				</button>
				<span>Master</span>
				<meter min="0" max="1" value={state.engine.meters?.master || 0} />
			</div>
		</div>
	);
}

const defaults = {
	enabled: true,
	text: 'Bedankt, {naam}!',
	image: '',
	sound: '',
	volume: 0.6,
	seconds: 6,
	x: 0.25,
	y: 0.08,
	w: 0.5,
	h: 0.16,
	color: '#ffffff',
	background: '#193349',
	animation: 'fade',
};
const events = {
	follow: 'Volger / abonnee',
	subscribe: 'Lid / sub',
	gift: 'Cadeau',
	raid: 'Raid',
	bits: 'Bits',
	superchat: 'Super Chat',
	sticker: 'Super Sticker',
	milestone: 'Mijlpaal',
	manual: 'Handmatig',
};
export function Notifications({ state, request, setTest }) {
	const [cfg, configure] = React.useState(state.alerts);
	const [kind, pick] = React.useState('follow');
	const [name, setName] = React.useState('Woody');
	const style = cfg.styles[kind] || defaults;
	const set = (patch) => configure({ ...cfg, styles: { ...cfg.styles, [kind]: { ...style, ...patch } } });
	const f = fields(style, set);
	const q = state.alert_queue;
	return (
		<div className="we-columns">
			<section>
				<h3>Meldingen</h3>
				<Toggle label="Platformmeldingen inschakelen" value={cfg.enabled} onChange={(enabled) => configure({ ...cfg, enabled })} />
				<p>Koppel Twitch of YouTube via Chatbot. Gebruik {'{naam}, {aantal} of {bedrag}'} in je tekst.</p>
				<div className="we-row">
					<Field label="Type" options={events} value={kind} onChange={pick} />
					<Toggle label="Actief" value={style.enabled} onChange={(enabled) => set({ enabled })} />
					{f('text', 'Meldingstekst')}
					{f('seconds', 'Duur (s)', 'number', { min: 1, max: 60 })}
					{f('animation', 'Animatie', 'text', { options: animations })}
					{f('image', 'Afbeelding', 'text', { options: { '': 'Geen', ...assetOptions(state, 'image') } })}
					{f('sound', 'Geluid', 'text', { options: { '': 'Geen', ...assetOptions(state, 'audio') } })}
					{f('volume', 'Volume', 'range', { min: 0, max: 1, step: 0.01 })}
					{f('color', 'Tekstkleur', 'color')}
					{f('background', 'Achtergrond', 'color')}
					{position(style, set)}
				</div>
				<div className="we-row">
					<button onClick={() => setTest({ style, at: Date.now() })}>Test alleen in voorbeeld</button>
					<button className="primary" onClick={() => request('PUT', '/alerts', cfg)}>
						Meldingen opslaan
					</button>
				</div>
			</section>
			<section>
				<h3>Wachtrij · {q.count}</h3>
				<p>{q.current || 'Geen melding in beeld'}</p>
				<div className="we-row">
					{Object.entries({ [q.paused ? 'resume' : 'pause']: q.paused ? 'Hervat' : 'Pauzeer volgende', skip: 'Sla over', clear: 'Wis alles' }).map(
						([action, label]) => (
							<button key={action} onClick={() => request('POST', '/alerts/' + action)}>
								{label}
							</button>
						),
					)}
				</div>
				<p>Handmatig uitzenden gebruikt de opgeslagen vormgeving voor het gekozen type.</p>
				<div className="we-row">
					<Field label="Naam ontvanger" value={name} onChange={setName} />
					<button
						className="danger"
						disabled={state.program.safe}
						onClick={() =>
							request('POST', '/alerts/manual', { kind, name, id: String(Date.now()), platform: 'local', timestamp: Date.now() / 1000 })
						}
					>
						Melding live tonen
					</button>
				</div>
			</section>
		</div>
	);
}
