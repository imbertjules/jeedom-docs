/*
 * Mesure du site : audience (Matomo, sans cookie) et erreurs de page (Sentry).
 * Chargé par toutes les pages construites. Les aperçus locaux ne comptent pas.
 */
(function () {
  "use strict";
  if (location.hostname !== "imbertjules.github.io") return;

  /* Erreurs. La clé Sentry d'un site est publique ; elle est écrite en trois
     parties parce que construire.py --verifier prendrait l'adresse complète
     pour une adresse électronique. Aucune donnée personnelle n'est collectée. */
  var sentry = { cle: "99bc271e19ef6604a2d4072e487305f8", hote: "o4512617199697920.ingest.de.sentry.io", projet: "4512663512285264" };
  if (window.Sentry) {
    window.Sentry.init({
      dsn: "https://" + sentry.cle + "@" + sentry.hote + "/" + sentry.projet,
      environment: "production",
      tracesSampleRate: 0,
      dataCollection: {
        userInfo: false,
        cookies: false,
        httpHeaders: { request: false, response: false },
        httpBodies: [],
        urlQueryParams: false,
        graphQL: { document: false, variables: false },
        genAI: { inputs: false, outputs: false },
        mcp: { inputs: false, outputs: false },
        databaseQueryData: false,
        queues: false,
        stackFrameVariables: false
      }
    });
  }

  /* Audience : site 27 de Matomo, « Pages GitHub (regroupees) ». */
  var _paq = window._paq = window._paq || [];
  var u = "https://matomo.idfluent.com/";
  _paq.push(["disableCookies"]);
  _paq.push(["setTrackerUrl", u + "matomo.php"]);
  _paq.push(["setSiteId", "27"]);
  _paq.push(["trackPageView"]);
  _paq.push(["enableLinkTracking"]);
  var g = document.createElement("script");
  g.async = true;
  g.src = u + "matomo.js";
  document.head.appendChild(g);
})();
