"""Un file illeggibile e' un rifiuto, non un'eccezione senza padrone.

``ImageHandler._handleFiles`` non gestiva l'errore del ``FileReader``: il
rifiuto saliva senza padrone, i file dopo sparivano e ``onChange`` non
arrivava. Ora il file si rifiuta con ``decode``, come farebbe il server.
"""

from __future__ import annotations

from support.js_harness import ASSETS, requires_node, run_js

pytestmark = requires_node

IMAGES = (ASSETS / "shared" / "image-handler.js").as_uri()


def test_an_unreadable_file_is_refused_and_the_rest_still_arrive() -> None:
    run_js(
        "import assert from 'node:assert/strict';\n"
        """
      let n = 0;
      globalThis.FileReader = class {
        readAsDataURL(file) {
          n += 1;
          setTimeout(() => {
            if (file.name === 'rotto.png') { this.error = new Error('NotReadableError'); this.onerror?.(); }
            else { this.result = 'data:x'; this.onload?.(); }
          }, 0);
        }
      };
      globalThis.console = { ...console, warn() {} };
      """
        f"const {{ ImageHandler }} = await import('{IMAGES}');\n"
        """
      const h = new ImageHandler();
      const refused = [];
      let changed = null;
      h.onReject = (r) => refused.push(r);
      h.onChange = (items) => { changed = items.map((i) => i.name); };
      await h._handleFiles([
        { name: 'rotto.png', type: 'image/png', size: 10 },
        { name: 'buono.png', type: 'image/png', size: 10 },
      ]);
      assert.deepEqual(refused, ['decode']);
      assert.deepEqual(changed, ['buono.png']);
      assert.equal(n, 2);
    """
    )
