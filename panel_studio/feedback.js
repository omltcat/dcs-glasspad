// Standalone examples. Each timer represents a delayed simulator sample.
import {mount, sync} from "/static/shared/primitives.js";

(() => {
  const test = document.getElementById("test");
  const lever = document.getElementById("lever");
  const reject = document.getElementById("reject");
  const track = document.getElementById("wheel");
  if (!test || !lever || !track || !(reject instanceof HTMLInputElement)) {
    throw new Error("Missing feedback example controls");
  }

  // A released contact can still have an illuminated lamp.
  const button = mount(test, {
    onPress: () => contact.request(true),
    onRelease: () => contact.request(false),
  });
  if ("isMoving" in button) throw new Error("Expected a button");
  const lamp = sync({
    mode: "authoritative", initial: false,
    render: lit => button.setState({lit}),
  });
  const contact = sync({
    mode: "local", initial: false,
    render: down => button.setState({state: down ? "down" : "up"}),
    send: down => setTimeout(() => lamp.receive(down), 500),
  });

  // The switch resolves pointer direction. This panel chooses the keyboard action.
  let game = "down";
  const handle = mount(lever, {
    onSelect(position) {
      if (position === null) position = lever.dataset.gpState === "down" ? "up" : "down";
      if (typeof position === "string") travel.request(position);
    },
  });
  if ("isMoving" in handle) throw new Error("Expected a switch");
  const travel = sync({
    mode: "optimistic", initial: game, timeoutMs: 800,
    render: state => handle.setState({state}),
    send(state) {
      const refused = reject.checked;
      setTimeout(() => {
        if (!refused) game = state;
        travel.receive(game);
      }, 500);
    },
  });

  /** @param {number} value Bounded position shown inside the dial box. */
  function readout(value) {
    if (track) track.textContent = value.toFixed(2);
  }
  // Bounded dials buffer simulator corrections internally until motion settles.
  const wheel = mount(track, {
    onLocalValue: readout,
    onDelta(motion) {
      if ("value" in motion) {
        const rounded = Math.round(motion.value * 4) / 4;
        setTimeout(() => wheel.setState({ value: rounded }), 500);
      }
    },
  });
  if (!("isMoving" in wheel)) throw new Error("Expected a dial");
  readout(0);
})();
