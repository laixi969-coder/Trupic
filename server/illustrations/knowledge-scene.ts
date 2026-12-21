import {Img, Line, makeScene2D, Node} from '@motion-canvas/2d';
import {clamp, createSignal, tween, waitFor} from '@motion-canvas/core';
import timeline from './timeline.json';

const backgrounds = import.meta.glob('./boards/*.svg', {eager: true, query: '?url', import: 'default'});

export default makeScene2D(function* (view) {
  const {width, height, shots} = timeline;
  for (const shot of shots) {
    const board = new Node({});
    view.add(board);
    board.add(new Img({src: backgrounds['./boards/' + shot.board] as string, width, height}));
    const ink = new Node({position: [-width / 2, -height / 2]});
    board.add(ink);
    const progress = createSignal(shot.startInk);
    shot.paths.forEach((path, i) => {
      const end = () => clamp(0, 1, progress() * shot.paths.length - i);
      ink.add(new Line({
        points: path.points as [number, number][], stroke: path.strokeColor,
        lineWidth: path.strokeWidth, lineJoin: 'round', end,
        opacity: () => end() > 0 ? 1 : 0,
        fill: () => end() >= 1 && path.backgroundColor !== 'transparent' ? path.backgroundColor : null,
      }));
    });
    yield* tween(shot.drawSeconds, value => progress(1 - (1 - shot.startInk) * (1 - value) ** 2));
    yield* waitFor(shot.end - shot.start - shot.drawSeconds);
    board.remove();
  }
});
