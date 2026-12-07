/* Ohne Inline-Handler, damit eine strikte Content-Security-Policy greifen kann. */
(function () {
  "use strict";

  document.addEventListener("click", function (ereignis) {
    var neueZeile = ereignis.target.closest("[data-zeile-hinzufuegen]");
    if (neueZeile) {
      var name = neueZeile.getAttribute("data-zeile-hinzufuegen");
      var vorlage = document.getElementById("vorlage-" + name);
      var tabelle = document.getElementById("tabelle-" + name);
      if (vorlage && tabelle) {
        var zeile = vorlage.content.firstElementChild.cloneNode(true);
        tabelle.tBodies[0].appendChild(zeile);
        zeile.querySelector("select, input").focus();
      }
      return;
    }

    var entfernen = ereignis.target.closest("[data-zeile-entfernen]");
    if (entfernen) {
      entfernen.closest("tr").remove();
      return;
    }

    var ausloeser = ereignis.target.closest("[data-nav-umschalten]");
    if (ausloeser) {
      var ziel = document.getElementById(ausloeser.getAttribute("data-nav-umschalten"));
      if (ziel) {
        ziel.classList.toggle("offen");
      }
      return;
    }

    var kopierer = ereignis.target.closest("[data-kopieren]");
    if (kopierer) {
      ereignis.preventDefault();
      var quelle = document.getElementById(kopierer.getAttribute("data-kopieren"));
      if (!quelle || !navigator.clipboard) {
        return;
      }
      navigator.clipboard.writeText(quelle.innerText).then(function () {
        var alt = kopierer.textContent;
        kopierer.textContent = "Kopiert";
        window.setTimeout(function () {
          kopierer.textContent = alt;
        }, 1500);
      });
      return;
    }

    var zurueck = ereignis.target.closest("[data-zurueck]");
    if (zurueck) {
      ereignis.preventDefault();
      window.history.back();
    }
  });

  document.addEventListener("submit", function (ereignis) {
    var frage = ereignis.target.getAttribute("data-bestaetigen");
    if (frage && !window.confirm(frage)) {
      ereignis.preventDefault();
    }
  });

  /* Bereiche mit data-abhaengig-von="<ID einer Checkbox>" erscheinen nur bei gesetztem Haken. */
  function abhaengigeBereiche() {
    document.querySelectorAll("[data-abhaengig-von]").forEach(function (bereich) {
      var schalter = document.getElementById(bereich.getAttribute("data-abhaengig-von"));
      if (!schalter) {
        return;
      }
      bereich.hidden = !schalter.checked;
      bereich.querySelectorAll("input, select, textarea").forEach(function (feld) {
        feld.disabled = !schalter.checked;
      });
    });
  }

  /* Felder mit data-nur-zeilentyp erscheinen nur, wenn die Auswahl der Zeile auf dem Wert aus
     data-zeilentyp steht. Sie bleiben aktiv, damit alle Spalten gleich viele Werte senden. */
  function zeilentyp(auswahl) {
    var passend = auswahl.value === auswahl.getAttribute("data-zeilentyp");
    auswahl.closest("tr").querySelectorAll("[data-nur-zeilentyp]").forEach(function (feld) {
      feld.hidden = !passend;
    });
  }

  document.addEventListener("change", function (ereignis) {
    if (ereignis.target.matches("input[type=checkbox]")) {
      abhaengigeBereiche();
    } else if (ereignis.target.matches("select[data-zeilentyp]")) {
      zeilentyp(ereignis.target);
    }
  });
  abhaengigeBereiche();
  document.querySelectorAll("select[data-zeilentyp]").forEach(zeilentyp);
})();
