/**
 * Side-effect CSS imports.
 *
 * `app/layout.tsx` does `import "./globals.css"`. Next's own types cover this,
 * but TypeScript 7 (and a fresh `tsc --noEmit` without a prior `next build`)
 * reports TS2882 for a side-effect import with no declaration. Declaring the
 * module here keeps the typecheck independent of build order.
 */
declare module "*.css";
