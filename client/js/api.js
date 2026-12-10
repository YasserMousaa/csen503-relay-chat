// Small wrapper around the server's HTTP (REST) endpoints.
// Real-time messages do NOT go through here — see connection.js.

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status; // 0 means "could not reach the server at all"
  }
}

async function request(method, path, { token, body } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Cannot reach the server. Are you on the same Wi-Fi?", 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new ApiError(data.error || `Request failed (${response.status})`, response.status);
  return data;
}

export const api = {
  register: (username, password) => request("POST", "/api/register", { body: { username, password } }),
  login: (username, password) => request("POST", "/api/login", { body: { username, password } }),
  logout: (token) => request("POST", "/api/logout", { token }),
  me: (token) => request("GET", "/api/me", { token }),
  users: (token) => request("GET", "/api/users", { token }),
  groups: (token) => request("GET", "/api/groups", { token }),
  createGroup: (token, name, members) => request("POST", "/api/groups", { token, body: { name, members } }),
};
