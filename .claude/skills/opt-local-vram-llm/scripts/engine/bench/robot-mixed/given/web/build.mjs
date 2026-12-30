// Removes the types of web/*.ts and writes web/dist/*.js for the browser. Given file: do not change it.
// Usage: node web/build.mjs     Exit: 0 done, 1 when a file cannot be translated (its name is printed).
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = dirname(fileURLToPath(import.meta.url));
mkdirSync(join(web, 'dist'), { recursive: true });
for (const name of readdirSync(web).filter((f) => f.endsWith('.ts') && !f.endsWith('.d.ts'))) {
  try {
    const code = stripTypeScriptTypes(readFileSync(join(web, name), 'utf8'));
    const js = code.replace(/((?:\bfrom|\bimport)\s*\(?\s*)(['"])(\.\.?\/[^'"]+)\.ts\2/g, '$1$2$3.js$2');
    writeFileSync(join(web, 'dist', name.replace(/\.ts$/, '.js')), js);
  } catch (e) {
    console.error(`${name}: ${e.message}`);
    process.exitCode = 1;
  }
}
