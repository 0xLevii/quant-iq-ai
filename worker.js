
export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return new Response("QUANT IQ AI Worker is online!");
    }

    return new Response("QUANT IQ AI");
  }
};
