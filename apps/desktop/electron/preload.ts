import { contextBridge, ipcRenderer, webUtils, type IpcRendererEvent } from "electron";
import type { BackendState, MementoBridge } from "./bridge";

const argument = (name: string): string =>
  process.argv.find((a) => a.startsWith(`--${name}=`))?.slice(name.length + 3) ?? "";

const bridge: MementoBridge = {
  platform: process.platform as MementoBridge["platform"],
  version: argument("memento-version"),
  backend: {
    current: () => ipcRenderer.invoke("backend:current"),
    restart: () => ipcRenderer.invoke("backend:restart"),
    onChange: (listener) => {
      const forward = (_event: IpcRendererEvent, state: BackendState): void => listener(state);
      ipcRenderer.on("backend:state", forward);
      return () => ipcRenderer.removeListener("backend:state", forward);
    },
  },
  pick: (options) => ipcRenderer.invoke("dialog:pick", options),
  pathOf: (file) => webUtils.getPathForFile(file),
  reveal: (path) => ipcRenderer.invoke("shell:reveal", path),
  openExternal: (url) => ipcRenderer.invoke("shell:open", url),
  copy: (text) => ipcRenderer.invoke("clipboard:write", text),
  openLogs: () => ipcRenderer.invoke("shell:logs"),
  setTheme: (theme, colors) => ipcRenderer.invoke("window:theme", theme, colors),
  licenses: () => ipcRenderer.invoke("app:licenses"),
};

contextBridge.exposeInMainWorld("memento", bridge);
