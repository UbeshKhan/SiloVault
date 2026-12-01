# SiloVault V0.1 dashboard refinement

## Established direction
- Adaptive light/dark theme, defaulting to the operating-system preference.
- Balanced desktop density.
- Preserve existing v0 component structure and soft glass visual language.
- Dark mode uses charcoal/indigo surfaces with restrained lavender accents.

## Changes
- Core design tokens and glass surfaces now use CSS variables.
- Theme cycle control in top bar: System → Dark → Light → System.
- Explicit theme choice persists in localStorage.
- System dark preference applies when no explicit choice is saved.
- Updated browser color-scheme metadata and title-bar surfaces.
- Replaced fictional greeting with product-oriented dashboard copy.
- Tightened main dashboard column gap slightly for balanced density.

## Limitations / QA required
- Prototype data remains demonstration data. Upload, provider connections, window controls and backend operations are not connected to the SiloVault API.
- Some original fixed light-mode utility accents remain and need visual browser QA, especially sidebar selection, status badges and white translucent hover states.
- This source refinement has not been build-verified. Run `pnpm install` then `pnpm build` before integration.
