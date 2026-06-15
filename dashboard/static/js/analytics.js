document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll("[data-query-form]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();

      var action = new URL(form.action, window.location.href);
      var params = new URLSearchParams(new FormData(form));
      action.search = params.toString();

      fetch(action.toString(), {
        method: form.method || "POST",
        headers: {
          Accept: "text/html"
        }
      })
        .then(function (response) {
          if (response.redirected) {
            window.location.href = response.url;
            return null;
          }
          return response.text();
        })
        .then(function (html) {
          if (html) {
            document.open();
            document.write(html);
            document.close();
          }
        })
        .catch(function () {
          window.location.reload();
        });
    });
  });

  document.querySelectorAll("[data-analytics-run]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      event.preventDefault();

      var action = new URL(form.action, window.location.href);
      var params = new URLSearchParams(new FormData(form));
      action.search = params.toString();

      fetch(action.toString(), {
        method: form.method || "POST",
        headers: {
          Accept: "application/json"
        }
      })
        .then(function (response) {
          return response.json().then(function (body) {
            return { ok: response.ok, body: body };
          });
        })
        .then(function (result) {
          var output = document.querySelector("[data-analytics-result]");
          if (output) {
            output.textContent = JSON.stringify(result.body, null, 2);
          }
          if (result.ok) {
            window.location.reload();
          }
        })
        .catch(function () {
          var output = document.querySelector("[data-analytics-result]");
          if (output) {
            output.textContent = "Analytics job failed.";
          }
        });
    });
  });

  document.querySelectorAll("[data-metrics-refresh]").forEach(function (button) {
    button.addEventListener("click", function () {
      fetch("/dashboard/metrics", {
        headers: {
          Accept: "application/json"
        }
      })
        .then(function (response) {
          return response.json().then(function (body) {
            return { ok: response.ok, body: body };
          });
        })
        .then(function (result) {
          var output = document.querySelector("[data-analytics-result]");
          if (output) {
            output.textContent = JSON.stringify(result.body, null, 2);
          }
        })
        .catch(function () {
          var output = document.querySelector("[data-analytics-result]");
          if (output) {
            output.textContent = "Metrics refresh failed.";
          }
        });
    });
  });
});
