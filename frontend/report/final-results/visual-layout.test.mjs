import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';

const page = readFileSync('report/final-results/page.css', 'utf8');
const matrix = readFileSync('report/final-results/sensitivity-matrix.css', 'utf8');
const rule = (css, selector) => {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const matches = [...css.matchAll(new RegExp(`${escaped}\\s*\\{([^}]*)\\}`, 'g'))];
  return matches.at(-1)?.[1] ?? '';
};

describe('final results layout', () => {
  it('groups chart labels and selectors with consistent readable spacing', () => {
    expect(rule(page, '.equity-chart__control-row')).toMatch(/gap:\s*\d+px\s+1[0-9]px/);
    expect(rule(page, '.equity-chart__group')).toMatch(/gap:\s*[6-9]px/);
    expect(rule(page, '.equity-chart__group > span')).toMatch(/font-size:\s*12px/);
    expect(rule(page, '.equity-chart__group select')).toMatch(/font-size:\s*12px/);
  });
  it('allows each matrix column space and keeps full descriptions readable', () => {
    expect(rule(matrix, 'table.data-table.sensitivity-matrix')).toMatch(/table-layout:\s*auto/);
    expect(rule(matrix, '.sensitivity-matrix th, .sensitivity-matrix td')).toMatch(/min-width:\s*1[4-9]0px/);
    expect(rule(matrix, '.sensitivity-matrix th small')).not.toMatch(/overflow-wrap:\s*anywhere/);
    expect(rule(matrix, '.sensitivity-matrix td small')).not.toMatch(/overflow-wrap:\s*anywhere/);
    expect(matrix).toMatch(/\.sensitivity-matrix tbody th:first-child\s*\{[^}]*position:\s*sticky/);
  });
  it('uses a wider content container while retaining prose limits', () => {
    expect(page).toMatch(/\.wrap\s*\{\s*max-width:\s*17[0-9]{2}px/);
    expect(rule(page, '.selected-context, .section-intro')).toMatch(/max-width:\s*95ch/);
  });
});
