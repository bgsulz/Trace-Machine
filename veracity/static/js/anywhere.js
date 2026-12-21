// Pages without a checker still accept a dropped or pasted image.
import { send } from "./handoff.js";
import { imageInput } from "./image_input.js";
import { isPrivate, ONE_AT_A_TIME, showOverlay } from "./privacy.js";

imageInput({
  highlight: showOverlay,
  files: files => {
    if (files.length === 1) send("/", {files});
    else if (isPrivate()) window.showToast(ONE_AT_A_TIME);
    else send("/batch", {files});
  },
  text: link => send("/", {link: link.split(/\s/)[0]}),
});
