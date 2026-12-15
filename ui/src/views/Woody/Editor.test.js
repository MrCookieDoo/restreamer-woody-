import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import Editor from './Editor';
import { arrange, template } from './composition';

test('a scene stays in preview until Take, including after undo and redo', async () => {
	const state = {
		program: { slots: ['c'], layout: 'six', border_color: '#000000', border_width: 4, safe: false },
		scenes: {},
		assets: {},
		cameras: { c: { name: 'Tuin' } },
		overlays: [],
		alerts: { enabled: false, styles: {} },
		alert_queue: { count: 0 },
		engine: {},
	};
	const request = jest.fn(async () => state);
	const restreamer = { StudioRequest: jest.fn(async () => ({ image: 'test' })) };
	render(<Editor state={state} request={request} restreamer={restreamer} />);
	fireEvent.change(screen.getByLabelText('Laag toevoegen'), { target: { value: 'text' } });
	fireEvent.change(screen.getByLabelText('Tekst'), { target: { value: 'Hallo' } });
	fireEvent.click(screen.getByText('Ongedaan'));
	expect(screen.getByLabelText('Tekst').value).toBe('Woody');
	fireEvent.click(screen.getByText('Opnieuw'));
	expect(screen.getByLabelText('Tekst').value).toBe('Hallo');
	expect(request).not.toHaveBeenCalled();
	fireEvent.click(screen.getByText('Neem live'));
	await waitFor(() =>
		expect(request).toHaveBeenCalledWith(
			'POST',
			'/program/take',
			expect.objectContaining({ layers: expect.arrayContaining([expect.objectContaining({ kind: 'text', text: 'Hallo' })]) }),
		),
	);
	fireEvent.click(screen.getByRole('button', { name: 'Meldingen' }));
	fireEvent.click(screen.getByText('Test alleen in voorbeeld'));
	expect(request).toHaveBeenCalledTimes(1);
});

test('dragging a group respects canvas boundaries and locked items', () => {
	const layers = template('2 × 2', ['a', 'b', 'c', 'd']).layers.map((l, i) => ({ ...l, group: 'test', locked: i === 3 }));
	const result = arrange(layers, layers[0], 0.1, 0.1, false);
	expect(result[0].x).toBe(0);
	expect(result[3]).toBe(layers[3]);
	expect(arrange(layers, layers[0], 2, 2, true)[0].w).toBe(1);
});
