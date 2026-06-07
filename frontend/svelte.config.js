import adapter from '@sveltejs/adapter-static';
import { vitePreprocess } from '@sveltejs/vite-plugin-svelte';

/** @type {import('@sveltejs/kit').Config} */
const config = {
  preprocess: vitePreprocess(),
  kit: {
    // SPA mode: prerender a fallback shell so client-side routing works offline.
    adapter: adapter({
      fallback: 'index.html',
      strict: false
    }),
    prerender: { entries: [] }
  }
};

export default config;
