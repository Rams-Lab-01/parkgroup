import React from 'react';
import {Audio, Composition, Series, staticFile} from 'remotion';
import {SCENES} from './scenes';
import durations from './durations.json';

const D = durations as Record<string, number>;
const ids = SCENES.map((_, i) => `s${String(i + 1).padStart(2, '0')}`);
const TOTAL = ids.reduce((a, id) => a + D[id], 0);

const Main: React.FC = () => (
	<Series>
		{SCENES.map((Scene, i) => (
			<Series.Sequence key={ids[i]} durationInFrames={D[ids[i]]}>
				<Scene />
				<Audio src={staticFile(`audio/${ids[i]}.wav`)} />
			</Series.Sequence>
		))}
	</Series>
);

export const RemotionRoot: React.FC = () => (
	<Composition id="briefing" component={Main} durationInFrames={TOTAL} fps={30} width={1920} height={1080} />
);
