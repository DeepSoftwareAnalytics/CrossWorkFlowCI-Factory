const fs = require('node:fs');
const Ajv = require('ajv');
const addFormats = require('ajv-formats');
const ajv = new Ajv({ strict: false, logger: false });
addFormats(ajv);
const schema = JSON.parse(fs.readFileSync('src/schemas/json/pnpm-workspace.json', 'utf8'));
const validate = ajv.compile(schema);
const fixtures = [
  ['string', 'example.com,localhost', true], ['true', true, true], ['false', false, true],
  ['null', null, true], ['integer', 42, false], ['list', [], false], ['object', {}, false]
];
let failures = 0;
for (const [name, value, expected] of fixtures) {
  const actual = validate({noProxy: value});
  if (actual !== expected) failures++;
  console.log(JSON.stringify({name, expected, actual}));
}
console.log(failures === 0 ? 'CONTRACT PASS' : 'CONTRACT FAIL');
process.exitCode = failures ? 1 : 0;
