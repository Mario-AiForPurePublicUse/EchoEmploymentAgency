import { renderFluffy } from '../fluffy/renderer.js';
/** Opt-in fluffy finish. No WebGL context is created until the first render. */
export const fluffy = {
    id: 'fluffy',
    margin: 3,
    render: (...args) => renderFluffy(...args),
};
//# sourceMappingURL=fluffy.js.map