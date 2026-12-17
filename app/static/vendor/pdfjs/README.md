# pdf.js (vendored)

- Package: `pdfjs-dist@6.5.438`, **legacy** build (includes polyfills for older
  browsers such as older iOS Safari). From the npm tarball, checked against the
  registry's sha512 integrity hash.
- Files: `build/pdf.min.mjs` and `build/pdf.worker.min.mjs` from `legacy/`.
- License: Apache-2.0 (see `LICENSE`), © Mozilla and contributors.
- Loaded only when a PDF preview is first opened. Served from this app, so no
  request goes to a third-party CDN.

To update: download the new `pdfjs-dist` tarball, verify its integrity hash,
copy the same two files and `LICENSE`, and update the version above.
