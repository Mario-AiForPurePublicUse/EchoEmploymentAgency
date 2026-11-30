import { renderGlass } from '../glass/renderer.js';
/** Opt-in glass finish. No WebGL context is created until the first render. */
export const glass = {
    id: 'glass',
    margin: 3,
    render: (...args) => renderGlass(...args),
};
//# sourceMappingURL=glass.js.map