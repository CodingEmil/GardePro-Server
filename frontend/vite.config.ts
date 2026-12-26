import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const server = 'http://localhost:5000';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy: { '/api': server, '/media': server, '/thumbnail': server, '/preview': server } },
  build: { outDir: '../dist', emptyOutDir: true },
});
