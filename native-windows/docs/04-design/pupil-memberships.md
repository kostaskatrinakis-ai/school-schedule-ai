# Optional composition editor

Emergency generation works without visiting the composition editor. Existing parallel and rotation definitions remain the primary group configuration. The optional editor exists only for schools that want exact cross-partition pupil coverage and already know the composition.

macOS uses a native SwiftUI sheet and standard picker, text fields, buttons, progress and discard confirmation. Windows uses a native Avalonia modal with the same behavior. The first paragraph states that composition is optional and names are unnecessary. Every group of the selected base class appears together with its expected count. Blank means unspecified; no composition is prefilled or fabricated.

The selector is disabled while changes are unsaved, and close/save are guarded during persistence. Errors remain in context. macOS inherits the application's light/dark/system appearance and accessibility behavior; the new form introduces no custom window chrome or fixed transparency styling. Layout was exercised at compact/wide widths and all three appearance modes. Windows was cross-built and its native projection tested; physical Windows GUI inspection remains outstanding.
