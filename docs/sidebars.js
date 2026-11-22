/** @type {import('@docusaurus/plugin-content-docs').SidebarsConfig} */
const sidebars = {
  docsSidebar: [
    'introduction',
    {
      type: 'category',
      label: 'Getting Started',
      items: [
        {
          type: 'category',
          label: 'Requirements',
          items: [
            'getting-started/requirements/cloning-repo',
            'getting-started/requirements/docker-requirements',
          ],
        },
        'getting-started/installation',
      ],
    },
    'configuration',
    {
      type: 'category',
      label: 'SDK',
      items: ['sdk/index', 'sdk/errors'],
    },
    {
      type: 'category',
      label: 'Guides',
      items: ['guides/run-locally', 'guides/external-llms', 'guides/end-to-end'],
    },
  ],
};

module.exports = sidebars;
