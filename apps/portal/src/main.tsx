import { Toasts } from "@memento/ui";
import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import "./app.css";
import { queryClient } from "./lib/api";

const dark = window.matchMedia("(prefers-color-scheme: dark)");
const applyTheme = (): void => void (document.documentElement.dataset.theme = dark.matches ? "dark" : "light");
applyTheme();
dark.addEventListener("change", applyTheme);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
        <Toasts className="pb-[calc(5rem+env(safe-area-inset-bottom))] sm:pb-6" />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
