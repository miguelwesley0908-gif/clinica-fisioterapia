document.addEventListener("DOMContentLoaded", () => {
  const service = document.querySelector("#appointment-service");
  const duration = document.querySelector("#appointment-duration");
  if (service && duration) {
    service.addEventListener("change", () => {
      const minutes = service.selectedOptions[0]?.dataset.duration;
      if (minutes) duration.value = minutes;
    });
  }

  const page = document.body.dataset.authPage;
  if (page === "confirmar" || page === "nova-senha") {
    const hash = new URLSearchParams(location.hash.slice(1));
    history.replaceState(null, "", location.pathname);
    const accessToken = hash.get("access_token");
    if (page === "confirmar") {
      const message = document.querySelector("#auth-callback-message");
      const refreshToken = hash.get("refresh_token");
      if (!accessToken || !refreshToken || hash.get("error")) {
        message.textContent = "Este link é inválido ou expirou. Solicite outro cadastro ou volte ao login.";
        return;
      }
      const form = document.createElement("form");
      form.method = "post";
      form.action = "/actions/auth/confirmar";
      for (const [name, value] of Object.entries({ access_token: accessToken, refresh_token: refreshToken })) {
        const input = document.createElement("input");
        input.type = "hidden";
        input.name = name;
        input.value = value;
        form.append(input);
      }
      document.body.append(form);
      form.submit();
    } else {
      const message = document.querySelector("#recovery-message");
      const form = document.querySelector(".auth-form");
      if (!accessToken || hash.get("type") !== "recovery") {
        message.hidden = false;
        form.hidden = true;
      } else {
        document.querySelector("#recovery-token").value = accessToken;
      }
    }
  }
});
