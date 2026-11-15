/** @type {import('@docusaurus/types').Config} */
const config = {
  title: 'Translate PDF',
  tagline: 'Translate scanned and digital PDFs',
  url: 'https://example.com',
  baseUrl: '/',
  onBrokenLinks: 'throw',
  markdown: {
    hooks: {
      onBrokenMarkdownLinks: 'throw',
    },
  },
  favicon: 'img/favicon.svg',
  presets: [
    [
      'classic',
      {
        docs: {
          routeBasePath: '/',
          sidebarPath: './sidebars.js',
        },
        blog: false,
        theme: {
          customCss: './src/css/custom.css',
        },
      },
    ],
  ],
  themeConfig: {
    navbar: {
      title: 'Translate PDF',
      items: [
        {
          type: 'doc',
          docId: 'introduction',
          position: 'left',
          label: 'Documentation',
        },
      ],
    },
    prism: {
      additionalLanguages: ['bash', 'powershell', 'yaml'],
    },
  },
};

module.exports = config;
