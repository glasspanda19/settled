// Up and down move to the next existing id and wrap at the ends.
// A one-step change is the spinner; a typed id is kept when it exists.
export function bindIdSelector(input, ids) {
  if (!input || !ids.length) return () => {};

  let current = ids.includes(Number(input.value)) ? Number(input.value) : ids[0];
  input.value = current;

  function move(direction) {
    const index = ids.indexOf(current);
    current = ids[(index + direction + ids.length) % ids.length];
    input.value = current;
  }

  function onKeyDown(event) {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    move(event.key === "ArrowUp" ? 1 : -1);
  }

  function onInput() {
    const next = Number(input.value);
    if (ids.includes(next)) {
      current = next;
      return;
    }
    if (next === current + 1) move(1);
    else if (next === current - 1) move(-1);
  }

  function onChange() {
    const next = Number(input.value);
    if (ids.includes(next)) {
      current = next;
      return;
    }
    current = ids.reduce((best, id) =>
      Math.abs(id - next) < Math.abs(best - next) ? id : best
    );
    input.value = current;
  }

  input.addEventListener("keydown", onKeyDown);
  input.addEventListener("input", onInput);
  input.addEventListener("change", onChange);

  return () => {
    input.removeEventListener("keydown", onKeyDown);
    input.removeEventListener("input", onInput);
    input.removeEventListener("change", onChange);
  };
}
