/**
 * A live avatar in any DOM element, without a framework.
 *
 *   const avatar = mountAvatar(el, { definition, color: '#1f7cf2', followPointer: true });
 *   avatar.update({ state: 'working', mood: 'happy' });
 *   avatar.destroy();
 *
 * Live avatars paint each frame to one canvas (see paint.ts): one compositor
 * layer and a small bitmap per avatar. `renderer: 'scene'` mounts a CSS 3D scene
 * instead, where every cross-section is its own small SVG and each frame only
 * writes a few CSS transforms; it costs a compositor layer per visible slice,
 * and is also the fallback where canvas is unavailable. `still` avatars are
 * static images and never animate. Every avatar on the page shares one
 * animation loop.
 */
import { createAnimator } from '../animator.js';
import { pointerGaze } from '../follow.js';
import { lookOf } from '../motion.js';
import { DEFAULT_COLOR, DEFAULT_EYE_COLOR, liveFrame, liveTransform, renderAvatarScene, renderAvatarSvg, sceneFrame } from '../render.js';
import { currentPointer, isHighRefresh, subscribeMountFrames } from './clock.js';
import { canvasMaterialOf } from './materials/material.js';
import { cancelDeferredCoat, canvasSupported, currentMaterialEpoch, mountCanvas, paintCanvas, paintLiveCanvas, releaseCanvas } from './paint.js';
import { trackPointer } from './pointer.js';
import { prefersReducedMotion } from './reduced.js';
function mountScene(el, definition, depth) {
    el.innerHTML = renderAvatarScene(definition, { depth });
    const q = (s) => el.querySelector(s);
    const stacks = { z: q('[data-stack="z"]'), x: q('[data-stack="x"]') };
    return {
        key: q('[data-avatar-scene]').dataset.avatarScene ?? '',
        geometry: geometryKey(definition),
        motion: q('[data-motion]'),
        view: q('[data-view]'),
        stacks,
        slices: { z: [...stacks.z.children], x: [...stacks.x.children] },
        eyes: [0, 1].map((i) => {
            const root = q(`[data-eye="${i}"]`);
            const morph = root.querySelector('[data-morph]');
            return { root, pill: root.querySelector('i'), arc: root.querySelector('svg'), morph, path: morph.querySelector('path') };
        }),
        fx: { back: q('[data-fx="back"]'), front: q('[data-fx="front"]') },
        last: {},
    };
}
/** Write a style property only when its value changed since the last frame. */
function put(m, key, el, prop, value) {
    if (m.last[key] === value)
        return;
    m.last[key] = value;
    el.style[prop] = value;
}
function apply(m, frame) {
    put(m, 'motion', m.motion, 'transform', frame.motion);
    put(m, 'view', m.view, 'transform', frame.view);
    // A body that has given way to a mark holds no layers.
    put(m, 'body', m.view, 'display', frame.body > 0 ? 'block' : 'none');
    for (const side of ['back', 'front']) {
        if (m.last[side] === frame[side])
            continue;
        m.last[side] = frame[side];
        m.fx[side].innerHTML = frame[side];
    }
    // display:none, not visibility: hidden slices would still each hold a 3D layer.
    put(m, 'z', m.stacks.z, 'display', frame.stack === 'z' ? 'block' : 'none');
    put(m, 'x', m.stacks.x, 'display', frame.stack === 'x' ? 'block' : 'none');
    const slices = m.slices[frame.stack];
    frame.slices.forEach((shown, i) => slices[i] && put(m, `${frame.stack}${i}`, slices[i], 'display', shown ? 'block' : 'none'));
    frame.eyes.forEach((eye, i) => {
        const e = m.eyes[i];
        put(m, `e${i}`, e.root, 'transform', eye.transform);
        put(m, `v${i}`, e.root, 'visibility', eye.visible ? 'visible' : 'hidden');
        put(m, `p${i}`, e.pill, 'transform', eye.pill);
        put(m, `ph${i}`, e.pill, 'display', eye.happy || eye.d ? 'none' : 'block');
        put(m, `a${i}`, e.arc, 'display', eye.happy && !eye.d ? 'block' : 'none');
        put(m, `m${i}`, e.morph, 'display', eye.d ? 'block' : 'none');
        if (eye.d && m.last[`d${i}`] !== eye.d) {
            m.last[`d${i}`] = eye.d;
            e.path.setAttribute('d', eye.d);
        }
    });
}
const HEX = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i;
const isHex = (c) => c === undefined || HEX.test(c);
const keys = new WeakMap();
/** Everything in a definition the static scene markup depends on. */
function geometryKey(definition) {
    let key = keys.get(definition);
    if (key === undefined) {
        key = JSON.stringify([definition?.id, definition?.name, definition?.body?.path, definition?.eyes]);
        keys.set(definition, key);
    }
    return key;
}
/** Midpoint between the eyes as a fraction of the (square, 100-unit) box: the look starts there. */
function eyesOrigin(definition) {
    const { x, y } = definition.eyes ?? {};
    const at = (v) => (typeof v === 'number' && Number.isFinite(v) ? Math.min(1, Math.max(0, v / 100)) : 0.5);
    return { x: at(x), y: at(y) };
}
/** Avatars smaller than this (CSS px), or in calm steady motion, redraw at SMALL_FPS. */
const SMALL_SIZE = 128;
const SMALL_FPS = 30;
/** Cap live redraws at 60 fps on >= 110 Hz displays so 120 Hz+ ProMotion doesn't do 2x redundant work. */
const MAX_FPS = 60;
/** How far outside the viewport (CSS px) avatars keep animating, so they are already moving as they scroll in. */
const VIEW_MARGIN = 100;
/**
 * The frame that last painted a material still. They take turns, one a frame: the first paint of a
 * shape prepares its geometry, and a gallery that changes finish asks for all of its stills at once.
 */
let materialStillAt = -1;
export function mountAvatar(host, initial) {
    let opts = { ...initial };
    const animator = createAnimator();
    let rect = null;
    let scene = null;
    let surface = null;
    let lastStill = '';
    let failed = false;
    let dirty = true;
    let releasePointer = null;
    let size = host.clientWidth;
    const resize = typeof ResizeObserver === 'undefined'
        ? null
        : new ResizeObserver(([entry]) => {
            const next = entry.contentRect.width;
            if (next === size)
                return;
            size = next;
            dirty = true;
            frames.request();
        });
    /** Whether the host is in or near the viewport. Offscreen, a live avatar only redraws after a change. */
    let visible = true;
    const intersect = typeof IntersectionObserver === 'undefined'
        ? null
        : new IntersectionObserver((entries) => {
            const next = entries[entries.length - 1].isIntersecting;
            if (next === visible)
                return;
            visible = next;
            if (!visible && surface)
                cancelDeferredCoat(surface);
            if (visible)
                frames.request();
        }, { rootMargin: `${VIEW_MARGIN}px` });
    if (getComputedStyle(host).position === 'static')
        host.style.position = 'relative';
    const syncHost = () => {
        host.style.color = opts.color ?? DEFAULT_COLOR;
        host.style.setProperty('--avatar-ink', opts.eyeColor ?? DEFAULT_EYE_COLOR);
        const decorative = opts.label === '';
        if (decorative) {
            host.removeAttribute('role');
            host.removeAttribute('aria-label');
            host.setAttribute('aria-hidden', 'true');
        }
        else {
            host.setAttribute('role', 'img');
            host.setAttribute('aria-label', opts.label ?? opts.definition?.name ?? 'Avatar');
            host.removeAttribute('aria-hidden');
        }
        const wantsPointer = !!opts.followPointer && !opts.still;
        if (wantsPointer && !releasePointer)
            releasePointer = trackPointer();
        else if (!wantsPointer && releasePointer) {
            releasePointer();
            releasePointer = null;
        }
    };
    const clear = () => {
        if (surface)
            releaseCanvas(surface);
        host.textContent = '';
        scene = null;
        surface = null;
        lastStill = '';
    };
    /** Imported materials use a painted canvas even for stills. */
    const canvasMaterial = () => canvasMaterialOf(opts.material) !== null && opts.renderer !== 'scene' && canvasSupported();
    let lastEyeKey = '';
    let calmFrame = false;
    let stillEpoch = -1;
    const ensureSurface = (p) => {
        if (scene || lastStill)
            clear();
        const key = `${geometryKey(p.definition)}|${p.depth}`;
        if (!surface || surface.key !== key || !host.contains(surface.canvas)) {
            if (surface)
                releaseCanvas(surface);
            surface = mountCanvas(host, key, p.definition, p.depth);
        }
        return surface;
    };
    const resolveColors = (p, fallbackFill, fallbackInk) => {
        // Any CSS color works, as in the scene: one that is not hex is read back every frame from the
        // host's computed `color` and --avatar-ink (which syncHost sets), so themes apply live.
        const css = isHex(p.color) && isHex(p.eyeColor) ? null : getComputedStyle(host);
        return {
            fill: css && !isHex(p.color) ? css.color || fallbackFill : fallbackFill,
            ink: css && !isHex(p.eyeColor) ? css.getPropertyValue('--avatar-ink').trim() || fallbackInk : fallbackInk,
        };
    };
    const paintStill = (p, options) => {
        const flat = liveFrame(p.definition, { ...options, color: p.color, eyeColor: p.eyeColor });
        const target = ensureSurface(p);
        const { fill, ink } = resolveColors(p, flat.color, flat.ink);
        paintCanvas(target, flat, size, fill, ink, p.material);
        stillEpoch = currentMaterialEpoch();
    };
    const draw = (time, pointer) => {
        const p = opts;
        const reducedMotion = p.reducedMotion === 'system' || p.reducedMotion === undefined ? prefersReducedMotion() : p.reducedMotion;
        const now = performance.now();
        // `mood: 'idle' | 'thinking'` are the states they were before `state` existed.
        const look = lookOf({ state: p.state, mood: p.mood, motion: p.mood });
        try {
            if (p.still) {
                const options = {
                    color: p.color,
                    eyeColor: p.eyeColor,
                    depth: p.depth,
                    state: look.state,
                    mood: look.mood,
                    view: p.view,
                    gaze: p.lookAt ?? undefined,
                    reducedMotion: true,
                };
                if (canvasMaterial()) {
                    // Nothing to paint until the host has a size; the resize that gives it one redraws.
                    if (size > 0)
                        paintStill(p, { ...options, size });
                    failed = false;
                    return false;
                }
                if (scene || surface)
                    clear();
                const svg = renderAvatarSvg(p.definition, options);
                // The engine derives SVG ids from geometry, so repeated avatars can share them safely.
                if (svg !== lastStill) {
                    host.innerHTML = svg;
                    lastStill = svg;
                }
                failed = false;
                return false;
            }
            if (lastStill)
                clear();
            const target = p.lookAt
                ? p.lookAt
                : p.followPointer && pointer && rect && rect.width > 0
                    ? pointerGaze(pointer, rect, eyesOrigin(p.definition))
                    : null;
            const step = animator.step({ now, state: look.state, mood: look.mood, target, hold: p.holdGaze, reducedMotion });
            const options = {
                depth: p.depth,
                state: look.state,
                mood: look.mood,
                stateAge: step.stateAge,
                motionBlend: step.motionBlend,
                size: size || undefined,
                time,
                gaze: step.gaze,
                view: p.view,
                reducedMotion,
            };
            const isCalmState = !step.moving && look.mood !== 'happy' && (look.state === 'idle' || look.state === 'waiting' || look.state === 'done');
            if (p.renderer !== 'scene' && canvasSupported()) {
                const target = ensureSurface(p);
                const transform = liveTransform(p.definition, { ...options, color: p.color, eyeColor: p.eyeColor });
                const { fill, ink } = resolveColors(p, transform.color, transform.ink);
                // Never defer an offscreen dirty update so offscreen bitmaps stay current for printing.
                const { eyesKey, deferred } = paintLiveCanvas(target, transform, size, fill, ink, p.material, visible ? time : -1);
                calmFrame = !deferred && isCalmState && !transform.hasOverlay && eyesKey === lastEyeKey;
                lastEyeKey = eyesKey;
                failed = false;
                return !reducedMotion || step.moving || deferred;
            }
            if (surface)
                clear();
            const frame = sceneFrame(p.definition, { ...options, color: p.color });
            if (!scene || scene.key !== frame.scene || scene.geometry !== geometryKey(p.definition) || !host.contains(scene.view)) {
                scene = mountScene(host, p.definition, p.depth);
            }
            apply(scene, frame);
            calmFrame = isCalmState && frame.back === '' && frame.front === '';
            failed = false;
            return !reducedMotion || step.moving;
        }
        catch (error) {
            if (!failed) {
                clear();
                console.error('open-bot-avatar: render failed', error);
                failed = true;
            }
            return false;
        }
    };
    syncHost();
    const frames = subscribeMountFrames({
        measure: () => {
            rect = currentPointer() && visible && opts.followPointer && !opts.still && !opts.holdGaze && !opts.lookAt ? host.getBoundingClientRect() : null;
        },
        draw: (time, pointer) => {
            // Stills, and live avatars out of view, only redraw after a change (or after WebGL context restore).
            const materialStale = !!opts.still && size > 0 && canvasMaterial() && stillEpoch !== currentMaterialEpoch();
            if ((opts.still || !visible) && !dirty && !materialStale)
                return false;
            if (opts.still && size > 0 && canvasMaterial()) {
                if (materialStillAt === time)
                    return true;
                materialStillAt = time;
            }
            dirty = false;
            calmFrame = false;
            const more = draw(time, pointer);
            if (!visible || !more)
                return false;
            if ((size > 0 && size < SMALL_SIZE) || calmFrame)
                return 1 / SMALL_FPS;
            return isHighRefresh() ? 1 / MAX_FPS : true;
        },
    }, () => {
        if (opts.still || !visible)
            return true;
        // Pointer-relative layout, CSS themes and custom pose functions can change without update().
        // Keep sampling them when other avatars run, as before, without keeping the clock awake.
        return !failed && !(opts.followPointer && !opts.holdGaze && !opts.lookAt) &&
            isHex(opts.color) && isHex(opts.eyeColor) && typeof opts.state !== 'object';
    });
    resize?.observe(host);
    intersect?.observe(host);
    return {
        update(next) {
            opts = { ...opts, ...next };
            syncHost();
            dirty = true;
            frames.request();
        },
        destroy() {
            frames.unsubscribe();
            resize?.disconnect();
            intersect?.disconnect();
            releasePointer?.();
            releasePointer = null;
            clear();
        },
    };
}
//# sourceMappingURL=mount.js.map