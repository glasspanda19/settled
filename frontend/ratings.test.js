import test from "node:test";
import assert from "node:assert/strict";
import { parseRatings } from "./src/ratings.js";

test("IMDb 6/10 and 10/10 stay distinct", () => {
  const file =
    '\uFEFFTitle,Year,Your Rating,IMDb Rating\r\n"One, Two",2020,6,9.1\r\nSecond,2019,10,3.8';
  assert.deepEqual(parseRatings(file), {
    source: "IMDb",
    invalid: 0,
    history: [
      { title: "One, Two", year: 2020, rating: 3 },
      { title: "Second", year: 2019, rating: 5 },
    ],
  });
});
test("Letterboxd keeps half stars and escaped quotes", () => {
  const result = parseRatings(
    'Name,Year,Rating\n"Say ""Hi""",1997,0.5\nOther,1994,4.5',
  );
  assert.equal(result.source, "Letterboxd");
  assert.equal(result.history[0].title, 'Say "Hi"');
  assert.deepEqual(
    result.history.map((x) => x.rating),
    [0.5, 4.5],
  );
});
test("Count invalid titles, years and ratings", () => {
  const result = parseRatings(
    "Year,Name,Rating\n1990,A,1\n,B,5\n1991,,5\n2000,D,8\n1980,E,2.7",
  );
  assert.equal(result.invalid, 4);
  assert.equal(result.history.length, 1);
});
test("Reject missing columns and malformed exports", () => {
  for (const s of [
    "",
    "Name,Year\nFilm,2001",
    'Name,Year,Rating\n"Test,1990,4',
    "Title,Year,Your Rating\nFilm,2011,4.5",
  ])
    assert.throws(() => parseRatings(s));
});
