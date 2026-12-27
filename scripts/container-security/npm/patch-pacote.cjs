// Bridge pacote's tar 7 stream call to tar 8's async API without changing
// npm's existing package filters, owner handling, or integrity checks.
const fs = require("node:fs");
const path = require("node:path");

const fetcher = path.join(process.argv[2], "npm/node_modules/pacote/lib/fetcher.js");
const source = fs.readFileSync(fetcher, "utf8");
const oldMethod = /^  #extract \(dest, tarball\) \{\n    const extractor = tar\.x\(this\.#tarxOptions\(\{ cwd: dest \}\)\)\n[\s\S]*?^  \}/m;
if (!oldMethod.test(source)) {
  throw new Error("The bundled pacote extraction API changed. Review the tar compatibility patch.");
}

const newMethod = `  async #extract (dest, tarball) {
    await tar.x({ ...this.#tarxOptions({ cwd: dest }), input: tarball })

    return {
      resolved: this.resolved,
      integrity: this.integrity && String(this.integrity),
      from: this.from,
    }
  }`;

fs.writeFileSync(fetcher, source.replace(oldMethod, newMethod));
