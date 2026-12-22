/* Bootstrap 5.3 transition for legacy HTML / crispy-bootstrap3 widgets.
 * Keep old selector hooks while applying corresponding Bootstrap 5 classes.
 * Remove this bridge once the remaining inherited templates are migrated.
 */
(() => {
    "use strict";

    const aliases = {
        "sr-only": "visually-hidden", "sr-only-focusable": "visually-hidden-focusable",
        "custom-select": "form-select", "custom-control": "form-check",
        "custom-switch": "form-switch", "custom-control-input": "form-check-input",
        "custom-control-label": "form-check-label", "badge-light": "text-bg-light",
        "badge-dark": "text-bg-dark", "float-left": "float-start",
        "float-right": "float-end", "text-left": "text-start", "text-right": "text-end",
        "font-weight-bold": "fw-bold", "font-weight-normal": "fw-normal",
        "font-italic": "fst-italic", "no-gutters": "g-0", "pull-left": "float-start",
        "pull-right": "float-end", "form-group": "mb-3", "btn-default": "btn-secondary"
    };

    function normalize(element) {
        if (!(element instanceof Element)) return;
        for (const name of Array.from(element.classList)) {
            let replacement = Object.hasOwn(aliases, name) ? aliases[name] : undefined;
            if (!replacement) {
                replacement = name.replace(/^([mp])([lr])(-.*)$/, (_, type, side, tail) =>
                    type + (side === "l" ? "s" : "e") + tail);
                replacement = replacement.replace(/^(float|text)(-[a-z]+)?-(left|right)$/,
                    (_, type, bp = "", side) => type + bp + (side === "left" ? "-start" : "-end"));
            }
            if (replacement !== name) element.classList.add(replacement);
        }
        for (const attr of ["toggle", "target", "dismiss", "parent", "ride", "slide"]) {
            const oldName = "data-" + attr;
            const newName = "data-bs-" + attr;
            const value = element.getAttribute(oldName);
            if (value !== null && !element.hasAttribute(newName)) {
                // Non-Bootstrap tooltip providers have their own data attributes.
                if (attr === "toggle" && !["modal", "collapse", "dropdown", "tab", "pill", "button", "offcanvas"].includes(value)) continue;
                element.setAttribute(newName, value);
            }
        }
    }

    const selector = "[class], [data-toggle], [data-target], [data-dismiss], [data-parent], [data-ride], [data-slide]";
    function normalizeTree(root) {
        normalize(root);
        root.querySelectorAll?.(selector).forEach(normalize);
    }
    normalizeTree(document.body);
    new MutationObserver((records) => {
        for (const record of records) {
            for (const node of record.addedNodes) {
                if (node instanceof Element) normalizeTree(node);
            }
        }
    }).observe(document.body, { childList: true, subtree: true });
})();
