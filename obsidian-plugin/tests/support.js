const path = require("path");
const Module = require("module");

const originalLoad = Module._load;
Module._load = function (request, ...rest) {
  if (request === "obsidian") {
    return originalLoad.call(this, path.join(__dirname, "obsidian-mock.js"), ...rest);
  }
  return originalLoad.call(this, request, ...rest);
};

module.exports = {
  pluginPath: path.join(__dirname, "..", "spring-audio-follow", "main.js"),
  get notesFolder() {
    if (!process.env.NOTES_FOLDER) {
      throw new Error("Define NOTES_FOLDER con la ruta de la carpeta 'Spring Start Here'");
    }
    return process.env.NOTES_FOLDER;
  },
  timingFolder: process.env.TIMING_FOLDER || path.join(__dirname, "timing"),
};
