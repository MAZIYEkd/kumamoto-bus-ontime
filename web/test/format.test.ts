import assert from "node:assert/strict";
import { test } from "node:test";
import type { Cell } from "../src/data.ts";
import { clock, clockHour, fold, MIN_N, minutes, percent, shade, signed } from "../src/format.ts";

const cell = (n: number, median: number): Cell => [n, median, median, 0, 0, 0, n, 1];

test("seconds become whole minutes with a sign", () => {
  assert.equal(signed(185), "+3");
  assert.equal(signed(-95), "\u22122");
  assert.equal(signed(20), "0");
  assert.equal(signed(-20), "0");
  assert.ok(Object.is(minutes(-20), 0) || minutes(-20) === 0);
});

test("a cell with too few records is never coloured", () => {
  assert.equal(shade(cell(MIN_N - 1, 900)), "few");
  assert.equal(shade(null), "few");
  assert.equal(shade(cell(MIN_N, 900)), "s4");
  assert.equal(shade(cell(MIN_N, 0)), "s0");
  assert.equal(shade(cell(MIN_N, -120)), "early");
});

test("percentages do not round to none or all", () => {
  assert.equal(percent(1, 1000), "0.1%");
  assert.equal(percent(1, 100000), "0.1%");
  assert.equal(percent(999, 1000), "99.9%");
  assert.equal(percent(0, 10), "0%");
  assert.equal(percent(10, 10), "100%");
  assert.equal(percent(0, 0), "–");
});

test("search ignores width, case and kana script", () => {
  assert.equal(fold("Ｃ３－３"), fold("c3-3"));
  assert.equal(fold("さくらまち"), fold("サクラマチ"));
});

test("hours after midnight and clock times are Japanese time", () => {
  assert.equal(clockHour(25), "1");
  assert.equal(clock(1798777977), "13:32");
});
