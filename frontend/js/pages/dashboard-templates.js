(function () {
  'use strict';

  const sidebar = document.getElementById('sidebar');
  const sidebarOverlay = document.getElementById('sidebar-overlay');
  const profileTrigger = document.getElementById('profile-trigger');
  const profileDropdown = document.getElementById('profile-dropdown');
  const recentChatsList = document.getElementById('recent-chats-list');
  const newChatBtn = document.getElementById('new-chat-btn');

  const connectionStatus = document.getElementById('connection-status');
  const statusIndicator = connectionStatus.querySelector('.status-indicator');
  const statusText = connectionStatus.querySelector('.status-text');

  const categoryFilters = document.getElementById('category-filters');
  const templatesTrack = document.getElementById('templates-track');
  const carouselPrev = document.getElementById('carousel-prev');
  const carouselNext = document.getElementById('carousel-next');

  const summaryPreview = document.getElementById('summary-preview');
  const summaryTitle = document.getElementById('summary-title');
  const summaryDescription = document.getElementById('summary-description');
  const summaryCancel = document.getElementById('summary-cancel');
  const summaryGenerate = document.getElementById('summary-generate');

  let selectedTemplateId = 'sales-analytics';
  let activeCategory = 'all';

  const templateCatalog = [
    {
      id: 'executive-overview',
      title: 'Executive Overview',
      description: 'High-level KPIs and trends for leadership at a glance.',
      category: 'sales',
      tags: ['KPIs', 'Trends'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="32" y="32" width="48" height="24" rx="4" fill="#1E3A8A" opacity="0.3"/>
          <rect x="32" y="64" width="80" height="12" rx="3" fill="#1E3A8A" opacity="0.2"/>
          <rect x="184" y="32" width="48" height="24" rx="4" fill="#0D9488" opacity="0.3"/>
          <rect x="184" y="64" width="80" height="12" rx="3" fill="#0D9488" opacity="0.2"/>
          <rect x="32" y="120" width="256" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="120" width="128" height="8" rx="2" fill="#1E3A8A"/>
          <rect x="32" y="140" width="256" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="140" width="180" height="8" rx="2" fill="#0D9488"/>
          <rect x="32" y="160" width="256" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="160" width="96" height="8" rx="2" fill="#F59E0B"/>
        </svg>
      `
    },
    {
      id: 'sales-analytics',
      title: 'Sales Analytics',
      description: 'Revenue, top products and regional sales performance.',
      category: 'sales',
      tags: ['KPIs', 'Charts', 'Table'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#FEF3C7" stroke="#FDE68A" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="32" y="32" width="56" height="20" rx="4" fill="#1E3A8A" opacity="0.3"/>
          <rect x="32" y="60" width="40" height="16" rx="3" fill="#F59E0B" opacity="0.3"/>
          <rect x="184" y="32" width="48" height="20" rx="4" fill="#0D9488" opacity="0.3"/>
          <rect x="184" y="60" width="56" height="16" rx="3" fill="#1E3A8A" opacity="0.3"/>
          <path d="M40 150 Q100 110 160 130 Q220 150 280 120" stroke="#1E3A8A" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          <circle cx="40" cy="150" r="4" fill="#1E3A8A"/>
          <circle cx="100" cy="110" r="4" fill="#1E3A8A"/>
          <circle cx="160" cy="130" r="4" fill="#1E3A8A"/>
          <circle cx="220" cy="150" r="4" fill="#1E3A8A"/>
          <circle cx="280" cy="120" r="4" fill="#1E3A8A"/>
          <rect x="32" y="160" width="100" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="148" y="160" width="100" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="264" y="160" width="40" height="16" rx="3" fill="#E2E8F0"/>
        </svg>
      `
    },
    {
      id: 'financial-performance',
      title: 'Financial Performance',
      description: 'Income, expenses and profit margins over time.',
      category: 'finance',
      tags: ['KPIs', 'Area chart'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#FEF2F2" stroke="#FECACA" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="32" y="32" width="56" height="20" rx="4" fill="#0D9488" opacity="0.3"/>
          <rect x="184" y="32" width="48" height="20" rx="4" fill="#DC2626" opacity="0.3"/>
          <path d="M32 170 L80 130 L128 150 L176 110 L224 130 L272 90" stroke="#0D9488" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          <path d="M32 170 L80 130 L128 150 L176 110 L224 130 L272 90 L272 170 L32 170 Z" fill="#0D9488" opacity="0.1"/>
          <path d="M32 170 L80 145 L128 155 L176 135 L224 140 L272 120" stroke="#DC2626" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          <path d="M32 170 L80 145 L128 155 L176 135 L224 140 L272 120 L272 170 L32 170 Z" fill="#DC2626" opacity="0.1"/>
          <rect x="32" y="172" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="132" y="172" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="232" y="172" width="56" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    {
      id: 'customer-growth',
      title: 'Customer Growth',
      description: 'Customer growth and segment insights.',
      category: 'customers',
      tags: ['KPIs', 'Segments'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#FEF3C7" stroke="#FDE68A" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#EDE9FE" stroke="#DDD6FE" stroke-width="1"/>
          <rect x="16" y="104" width="136" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="168" y="104" width="136" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="32" y="32" width="48" height="20" rx="4" fill="#F59E0B" opacity="0.3"/>
          <rect x="184" y="32" width="56" height="20" rx="4" fill="#7C3AED" opacity="0.3"/>
          <circle cx="84" cy="144" r="44" stroke="#E2E8F0" stroke-width="12" fill="none"/>
          <path d="M84 100 A44 44 0 0 1 128 100 A44 44 0 0 1 84 188" stroke="#1E3A8A" stroke-width="12" fill="none" stroke-linecap="round"/>
          <circle cx="252" cy="144" r="44" stroke="#E2E8F0" stroke-width="12" fill="none"/>
          <path d="M252 100 A44 44 0 0 1 296 100 A44 44 0 0 1 252 188" stroke="#0D9488" stroke-width="12" fill="none" stroke-linecap="round"/>
          <rect x="32" y="168" width="104" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="184" y="168" width="104" height="8" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    {
      id: 'marketing-campaigns',
      title: 'Marketing Campaigns',
      description: 'Campaign performance, ROI and funnel analysis.',
      category: 'marketing',
      tags: ['Funnel', 'ROI', 'Charts'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#FCE7F3" stroke="#FBCFE8" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#E0F2FE" stroke="#BAE6FD" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <path d="M160 28 L60 76 L60 116 L160 164 L260 116 L260 76 Z" fill="#EC4899" opacity="0.15" stroke="#EC4899" stroke-width="1.5"/>
          <path d="M160 44 L80 76 L80 116 L160 148 L240 116 L240 76 Z" fill="#0284C7" opacity="0.15" stroke="#0284C7" stroke-width="1.5"/>
          <path d="M160 60 L100 76 L100 116 L160 132 L220 116 L220 76 Z" fill="#7C3AED" opacity="0.15" stroke="#7C3AED" stroke-width="1.5"/>
          <rect x="32" y="120" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="120" width="48" height="12" rx="2" fill="#EC4899"/>
          <rect x="32" y="140" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="140" width="56" height="12" rx="2" fill="#0284C7"/>
          <rect x="32" y="160" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="160" width="60" height="12" rx="2" fill="#7C3AED"/>
          <rect x="144" y="120" width="144" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="120" width="72" height="8" rx="2" fill="#1E3A8A"/>
          <rect x="144" y="140" width="144" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="140" width="96" height="8" rx="2" fill="#0D9488"/>
          <rect x="144" y="160" width="144" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="160" width="48" height="8" rx="2" fill="#F59E0B"/>
        </svg>
      `
    },
    {
      id: 'operations-efficiency',
      title: 'Operations Efficiency',
      description: 'Process metrics, bottlenecks and throughput tracking.',
      category: 'operations',
      tags: ['Metrics', 'Process', 'Table'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="288" height="72" rx="8" fill="#F3F4F6" stroke="#D1D5DB" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="32" y="28" width="16" height="16" rx="3" fill="#1E3A8A"/>
          <rect x="56" y="28" width="100" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="32" y="52" width="16" height="16" rx="3" fill="#0D9488"/>
          <rect x="56" y="52" width="80" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="180" y="28" width="16" height="16" rx="3" fill="#F59E0B"/>
          <rect x="204" y="28" width="72" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="180" y="52" width="16" height="16" rx="3" fill="#DC2626"/>
          <rect x="204" y="52" width="64" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="32" y="120" width="256" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="32" y="120" width="180" height="16" rx="3" fill="#1E3A8A"/>
          <rect x="32" y="144" width="256" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="32" y="144" width="140" height="16" rx="3" fill="#0D9488"/>
          <rect x="32" y="168" width="256" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="32" y="168" width="96" height="16" rx="3" fill="#F59E0B"/>
        </svg>
      `
    },
    {
      id: 'product-performance',
      title: 'Product Performance',
      description: 'Product-level revenue, margins and inventory insights.',
      category: 'sales',
      tags: ['Products', 'Inventory', 'Charts'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="32" y="120" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="120" width="200" height="12" rx="2" fill="#1E3A8A"/>
          <rect x="32" y="140" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="140" width="160" height="12" rx="2" fill="#0D9488"/>
          <rect x="32" y="160" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="160" width="120" height="12" rx="2" fill="#F59E0B"/>
          <rect x="32" y="180" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="32" y="180" width="80" height="12" rx="2" fill="#7C3AED"/>
        </svg>
      `
    },
    {
      id: 'customer-retention',
      title: 'Customer Retention',
      description: 'Churn analysis, cohort retention and LTV tracking.',
      category: 'customers',
      tags: ['Churn', 'Cohorts', 'LTV'],
      previewSvg: `
        <svg viewBox="0 0 320 200" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="16" y="16" width="136" height="72" rx="8" fill="#FEF3C7" stroke="#FDE68A" stroke-width="1"/>
          <rect x="168" y="16" width="136" height="72" rx="8" fill="#FCE7F3" stroke="#FBCFE8" stroke-width="1"/>
          <rect x="16" y="104" width="288" height="80" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="40" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="40" y="120" width="8" height="52" rx="2" fill="#F59E0B"/>
          <rect x="56" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="56" y="120" width="8" height="48" rx="2" fill="#F59E0B"/>
          <rect x="72" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="72" y="120" width="8" height="44" rx="2" fill="#F59E0B"/>
          <rect x="88" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="88" y="120" width="8" height="40" rx="2" fill="#F59E0B"/>
          <rect x="104" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="104" y="120" width="8" height="36" rx="2" fill="#F59E0B"/>
          <rect x="120" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="120" y="120" width="8" height="32" rx="2" fill="#F59E0B"/>
          <rect x="136" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="136" y="120" width="8" height="28" rx="2" fill="#F59E0B"/>
          <rect x="152" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="152" y="120" width="8" height="24" rx="2" fill="#F59E0B"/>
          <rect x="168" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="168" y="120" width="8" height="20" rx="2" fill="#F59E0B"/>
          <path d="M36 148 L284 130" stroke="#DC2626" stroke-width="2" stroke-dasharray="4 4" fill="none" stroke-linecap="round"/>
        </svg>
      `
    }
  ];

  function init() {
    renderCategoryFilters();
    renderTemplates();
    updateCarouselButtons();
    updateSelectedSummary();
    setupEventListeners();
    updateConnectionStatus();
  }

  function renderCategoryFilters() {
    if (!categoryFilters) return;
    categoryFilters.innerHTML = `
      <button class="category-btn category-btn--active" role="tab" aria-selected="true" data-category="all">All Templates</button>
      <button class="category-btn" role="tab" aria-selected="false" data-category="sales">Sales</button>
      <button class="category-btn" role="tab" aria-selected="false" data-category="finance">Finance</button>
      <button class="category-btn" role="tab" aria-selected="false" data-category="customers">Customers</button>
      <button class="category-btn" role="tab" aria-selected="false" data-category="marketing">Marketing</button>
      <button class="category-btn" role="tab" aria-selected="false" data-category="operations">Operations</button>
    `;
  }

  function getFilteredTemplates() {
    if (activeCategory === 'all') {
      return templateCatalog;
    }
    return templateCatalog.filter(t => t.category === activeCategory);
  }

  function renderTemplates() {
    if (!templatesTrack) return;

    const filtered = getFilteredTemplates();

    templatesTrack.innerHTML = filtered.map(template => `
      <article class="template-card ${template.id === selectedTemplateId ? 'template-card--selected' : ''}"
             role="listitem"
             data-template-id="${template.id}"
             tabindex="0"
             aria-selected="${template.id === selectedTemplateId}"
             aria-label="${template.title} - ${template.description}">
        <div class="template-card__preview" aria-hidden="true">
          ${template.previewSvg}
        </div>
        <div class="template-card__content">
          <span class="template-card__category">${capitalizeFirst(template.category)}</span>
          <h3 class="template-card__title">${template.title}</h3>
          <p class="template-card__description">${template.description}</p>
          <div class="template-card__tags">
            ${template.tags.map(tag => `<span class="template-tag">${tag}</span>`).join('')}
          </div>
          <button class="template-card__selection" type="button" aria-label="${template.id === selectedTemplateId ? 'Deselect' : 'Select'} ${template.title}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>
            <span>${template.id === selectedTemplateId ? 'Selected' : 'Select'}</span>
          </button>
        </div>
      </article>
    `).join('');
  }

  function capitalizeFirst(str) {
    return str.charAt(0).toUpperCase() + str.slice(1);
  }

  function updateCarouselButtons() {
    if (!templatesTrack || !carouselPrev || !carouselNext) return;

    const scrollLeft = templatesTrack.scrollLeft;
    const scrollWidth = templatesTrack.scrollWidth;
    const clientWidth = templatesTrack.clientWidth;
    const maxScroll = scrollWidth - clientWidth;

    carouselPrev.hidden = scrollLeft <= 10;
    carouselNext.hidden = scrollLeft >= maxScroll - 10;
  }

  function scrollCarousel(direction) {
    if (!templatesTrack) return;

    const cardWidth = 336;
    const scrollAmount = cardWidth * (direction === 'next' ? 1 : -1);

    templatesTrack.scrollBy({
      left: scrollAmount,
      behavior: 'smooth'
    });

    setTimeout(updateCarouselButtons, 300);
  }

  function selectTemplate(templateId) {
    selectedTemplateId = templateId;
    renderTemplates();
    updateSelectedSummary();
  }

  function updateSelectedSummary() {
    const template = templateCatalog.find(t => t.id === selectedTemplateId);
    if (!template) return;

    if (summaryPreview) {
      summaryPreview.innerHTML = template.previewSvg;
    }
    if (summaryTitle) summaryTitle.textContent = template.title;
    if (summaryDescription) summaryDescription.textContent = template.description;
  }

  function setupEventListeners() {
    if (categoryFilters) {
      categoryFilters.addEventListener('click', function (e) {
        const btn = e.target.closest('.category-btn');
        if (!btn) return;

        const category = btn.dataset.category;
        if (category === activeCategory) return;

        activeCategory = category;

        categoryFilters.querySelectorAll('.category-btn').forEach(b => {
          b.classList.toggle('category-btn--active', b.dataset.category === category);
          b.setAttribute('aria-selected', b.dataset.category === category);
        });

        templatesTrack.scrollTo({ left: 0, behavior: 'smooth' });
        renderTemplates();
        updateCarouselButtons();
      });
    }

    if (templatesTrack) {
      templatesTrack.addEventListener('click', function (e) {
        const card = e.target.closest('.template-card');
        if (!card) return;

        const templateId = card.dataset.templateId;
        selectTemplate(templateId);
      });

      templatesTrack.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') {
          const card = e.target.closest('.template-card');
          if (card) {
            e.preventDefault();
            const templateId = card.dataset.templateId;
            selectTemplate(templateId);
          }
        }
      });

      templatesTrack.addEventListener('scroll', function () {
        updateCarouselButtons();
      });
    }

    if (carouselPrev) {
      carouselPrev.addEventListener('click', function () {
        scrollCarousel('prev');
      });
    }

    if (carouselNext) {
      carouselNext.addEventListener('click', function () {
        scrollCarousel('next');
      });
    }

    if (summaryCancel) {
      summaryCancel.addEventListener('click', function () {
        window.location.href = 'chat.html';
      });
    }

    if (summaryGenerate) {
      summaryGenerate.addEventListener('click', function () {
        try {
          sessionStorage.setItem('qa_selected_template', selectedTemplateId);
        } catch (e) {
          // ignore
        }
        window.location.href = 'dashboard-generating.html';
      });
    }

  }

  function updateConnectionStatus() {
    if (!window.QueryAgentDatabase) return;

    const isConnected = window.QueryAgentDatabase.isConnected();
    const config = window.QueryAgentDatabase.getCurrentConfig();

    if (isConnected && config) {
      statusIndicator.className = 'status-indicator status-indicator--connected';
      statusText.textContent = `Connected: ${config.name || config.database || 'PostgreSQL'}`;
      const statusLink = connectionStatus.querySelector('.status-link');
      if (statusLink) statusLink.hidden = true;
    } else {
      statusIndicator.className = 'status-indicator status-indicator--disconnected';
      statusText.textContent = 'Not connected';
      const statusLink = connectionStatus.querySelector('.status-link');
      if (statusLink) statusLink.hidden = false;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();