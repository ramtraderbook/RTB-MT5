import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

describe('responsive percentile values', () => {
  it('keeps values together and gives narrow cards two columns', () => {
    const css = readFileSync('report/final-results/polish.css', 'utf8');
    expect(css).toMatch(/\.percentile-row strong\s*\{[^}]*white-space:\s*nowrap/s);
    expect(css).toMatch(/\.percentile-row\s*\{[^}]*grid-template-columns:\s*repeat\(2,/s);
  });
});
