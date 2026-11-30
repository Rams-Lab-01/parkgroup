import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {loadFont} from '@remotion/google-fonts/Inter';

export const {fontFamily} = loadFont();

export const C = {
	navy: '#203068', cyan: '#38BDF8', panel: '#F2F4F8', bg: '#F8FAFC', ink: '#1E293B', mute: '#64748B',
	line: '#D8DEE9', hold: '#B45309', stop: '#B91C1C', ready: '#0E7490', white: '#FFFFFF',
	ibrahim: '#203068', azzum: '#0284C7', fasil: '#0E7490',
};

/** fade + rise in, starting at frame `at` */
export const useIn = (at = 0, dist = 24) => {
	const f = useCurrentFrame();
	const {fps} = useVideoConfig();
	const s = spring({frame: f - at, fps, config: {damping: 200}});
	return {opacity: s, transform: `translateY(${(1 - s) * dist}px)`};
};

export const In: React.FC<{at?: number; style?: React.CSSProperties; children: React.ReactNode}> = ({at = 0, style, children}) => (
	<div style={{...useIn(at), ...style}}>{children}</div>
);

export const Count: React.FC<{to: number; at?: number; dur?: number; decimals?: number}> = ({to, at = 0, dur = 40, decimals = 0}) => {
	const f = useCurrentFrame();
	const v = interpolate(f, [at, at + dur], [0, to], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
	return <>{v.toLocaleString('en-US', {minimumFractionDigits: decimals, maximumFractionDigits: decimals})}</>;
};

/** page frame: header bar, scene title, footer progress */
export const Page: React.FC<{n: number; total: number; kicker: string; title: string; children: React.ReactNode}> = ({n, total, kicker, title, children}) => {
	const f = useCurrentFrame();
	const {durationInFrames} = useVideoConfig();
	const fadeOut = interpolate(f, [durationInFrames - 12, durationInFrames], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
	return (
		<AbsoluteFill style={{background: C.bg, fontFamily, color: C.ink, opacity: fadeOut}}>
			<div style={{height: 84, background: C.navy, display: 'flex', alignItems: 'center', padding: '0 72px', justifyContent: 'space-between'}}>
				<div style={{color: C.white, fontSize: 26, fontWeight: 600, letterSpacing: 0.3}}>
					Bank reconciliation <span style={{color: C.cyan}}>·</span> Team briefing
				</div>
				<div style={{color: '#C7D2FE', fontSize: 22}}>19 November 2026</div>
			</div>
			<div style={{padding: '48px 72px 0 72px'}}>
				<In><div style={{color: C.cyan, fontSize: 24, fontWeight: 700, letterSpacing: 2, textTransform: 'uppercase'}}>{kicker}</div></In>
				<In at={4}><div style={{fontSize: 60, fontWeight: 800, color: C.navy, marginTop: 6, lineHeight: 1.1}}>{title}</div></In>
			</div>
			<div style={{position: 'absolute', top: 290, left: 72, right: 72, bottom: 90}}>{children}</div>
			<div style={{position: 'absolute', bottom: 34, left: 72, right: 72, display: 'flex', alignItems: 'center', gap: 18}}>
				<div style={{flex: 1, height: 6, background: C.line, borderRadius: 3}}>
					<div style={{width: `${(n / total) * 100}%`, height: 6, background: C.cyan, borderRadius: 3}} />
				</div>
				<div style={{fontSize: 20, color: C.mute}}>{n} / {total}</div>
			</div>
		</AbsoluteFill>
	);
};

export const Card: React.FC<{at?: number; accent?: string; style?: React.CSSProperties; children: React.ReactNode}> = ({at = 0, accent = C.navy, style, children}) => (
	<div style={{...useIn(at), background: C.white, borderRadius: 18, boxShadow: '0 6px 24px rgba(32,48,104,0.10)', borderTop: `8px solid ${accent}`,
		padding: '28px 34px', ...style}}>{children}</div>
);

export const Pill: React.FC<{color: string; children: React.ReactNode}> = ({color, children}) => (
	<span style={{display: 'inline-block', padding: '6px 16px', borderRadius: 999, background: color, color: C.white, fontSize: 22, fontWeight: 700}}>{children}</span>
);

/** highlight box that pulses in at `at` */
export const Hi: React.FC<{at: number; children: React.ReactNode; color?: string}> = ({at, children, color = C.cyan}) => {
	const f = useCurrentFrame();
	const on = interpolate(f, [at, at + 10], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
	return <div style={{outline: `4px solid rgba(56,189,248,${on})`, background: `rgba(56,189,248,${on * 0.10})`, borderRadius: 10,
		transition: 'none', outlineOffset: 2, borderColor: color}}>{children}</div>;
};
