import React from "react";
import { createRoot } from "react-dom/client";

import "./styles/reset.css";
import "./styles/tokens.css";
import "./styles/layout.css";
import "./styles/components.css";
import "./styles/utilities.css";
import i18n from "./i18n";
import App from "./App";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {i18n.resolvedLanguage ? <App /> : (
      <main className="page">
        <div className="workspace callout" role="alert">
          <strong>Could not load the language files.</strong>
          <div className="actions">
            <button className="btn secondary" type="button" onClick={() => window.location.reload()}>
              Try again
            </button>
          </div>
        </div>
      </main>
    )}
  </React.StrictMode>
);
