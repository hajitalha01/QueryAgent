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

  const progressChecklist = document.getElementById('progress-checklist');
  const progressBarContainer = document.getElementById('progress-bar-container');
  const progressBarFill = document.getElementById('progress-bar-fill');
  const progressStepIndicator = document.getElementById('progress-step-indicator');
  const progressPercentage = document.getElementById('progress-percentage');
  const backendNotice = document.getElementById('backend-notice');

  const previewCategory = document.getElementById('preview-category');
  const previewTemplateName = document.getElementById('preview-template-name');
  const previewStructure = document.getElementById('preview-structure');
  const previewCompletion = document.getElementById('preview-completion');

  const generationSteps = [
    { id: 'understanding', label: 'Understanding your data' },
    { id: 'choosing', label: 'Choosing the most relevant insights' },
    { id: 'filling', label: 'Filling the Sales Analytics layout' },
    { id: 'finishing', label: 'Finishing touches' }
  ];

  let selectedTemplate = null;

  const templatePreviews = {
    'sales-analytics': {
      category: 'Sales',
      name: 'Sales Analytics',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#FEF3C7" stroke="#FDE68A" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="28" y="28" width="56" height="20" rx="4" fill="#1E3A8A" opacity="0.3"/>
          <rect x="28" y="56" width="40" height="16" rx="3" fill="#F59E0B" opacity="0.3"/>
          <rect x="180" y="28" width="48" height="20" rx="4" fill="#0D9488" opacity="0.3"/>
          <rect x="180" y="56" width="56" height="16" rx="3" fill="#1E3A8A" opacity="0.3"/>
          <path d="M28 180 Q80 140 140 160 Q200 180 260 150" stroke="#1E3A8A" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          <circle cx="28" cy="180" r="4" fill="#1E3A8A"/>
          <circle cx="80" cy="140" r="4" fill="#1E3A8A"/>
          <circle cx="140" cy="160" r="4" fill="#1E3A8A"/>
          <circle cx="200" cy="180" r="4" fill="#1E3A8A"/>
          <circle cx="260" cy="150" r="4" fill="#1E3A8A"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="72" height="12" rx="2" fill="#1E3A8A"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="56" height="12" rx="2" fill="#0D9488"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="48" height="12" rx="2" fill="#F59E0B"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="80" height="12" rx="2" fill="#0D9488"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="292" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="292" width="40" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'executive-overview': {
      category: 'Sales',
      name: 'Executive Overview',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="28" y="28" width="48" height="24" rx="4" fill="#1E3A8A" opacity="0.3"/>
          <rect x="28" y="60" width="80" height="12" rx="3" fill="#1E3A8A" opacity="0.2"/>
          <rect x="180" y="28" width="48" height="24" rx="4" fill="#0D9488" opacity="0.3"/>
          <rect x="180" y="60" width="80" height="12" rx="3" fill="#0D9488" opacity="0.2"/>
          <rect x="28" y="120" width="256" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="120" width="128" height="8" rx="2" fill="#1E3A8A"/>
          <rect x="28" y="140" width="256" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="140" width="180" height="8" rx="2" fill="#0D9488"/>
          <rect x="28" y="160" width="256" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="160" width="96" height="8" rx="2" fill="#F59E0B"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="72" height="12" rx="2" fill="#1E3A8A"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="56" height="12" rx="2" fill="#0D9488"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="256" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'financial-performance': {
      category: 'Finance',
      name: 'Financial Performance',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#FEF2F2" stroke="#FECACA" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="28" y="28" width="56" height="20" rx="4" fill="#0D9488" opacity="0.3"/>
          <rect x="180" y="28" width="48" height="20" rx="4" fill="#DC2626" opacity="0.3"/>
          <path d="M28 180 L76 140 L124 160 L172 120 L220 140 L268 100" stroke="#0D9488" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          <path d="M28 180 L76 140 L124 160 L172 120 L220 140 L268 100 L268 180 L28 180 Z" fill="#0D9488" opacity="0.1"/>
          <path d="M28 180 L76 155 L124 165 L172 145 L220 150 L268 130" stroke="#DC2626" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
          <path d="M28 180 L76 155 L124 165 L172 145 L220 150 L268 130 L268 180 L28 180 Z" fill="#DC2626" opacity="0.1"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="72" height="12" rx="2" fill="#0D9488"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="48" height="12" rx="2" fill="#DC2626"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="256" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'customer-growth': {
      category: 'Customers',
      name: 'Customer Growth',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#FEF3C7" stroke="#FDE68A" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#EDE9FE" stroke="#DDD6FE" stroke-width="1"/>
          <rect x="12" y="104" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="104" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="28" y="28" width="48" height="20" rx="4" fill="#F59E0B" opacity="0.3"/>
          <rect x="180" y="28" width="56" height="20" rx="4" fill="#7C3AED" opacity="0.3"/>
          <circle cx="100" cy="154" r="44" stroke="#E2E8F0" stroke-width="12" fill="none"/>
          <path d="M100 110 A44 44 0 0 1 144 110 A44 44 0 0 1 100 198" stroke="#1E3A8A" stroke-width="12" fill="none" stroke-linecap="round"/>
          <circle cx="268" cy="154" r="44" stroke="#E2E8F0" stroke-width="12" fill="none"/>
          <path d="M268 110 A44 44 0 0 1 312 110 A44 44 0 0 1 268 198" stroke="#0D9488" stroke-width="12" fill="none" stroke-linecap="round"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="64" height="12" rx="2" fill="#F59E0B"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="56" height="12" rx="2" fill="#7C3AED"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="256" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'marketing-campaigns': {
      category: 'Marketing',
      name: 'Marketing Campaigns',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#FCE7F3" stroke="#FBCFE8" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#E0F2FE" stroke="#BAE6FD" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <path d="M160 24 L60 72 L60 112 L160 160 L260 112 L260 72 Z" fill="#EC4899" opacity="0.15" stroke="#EC4899" stroke-width="1.5"/>
          <path d="M160 40 L80 72 L80 112 L160 144 L240 112 L240 72 Z" fill="#0284C7" opacity="0.15" stroke="#0284C7" stroke-width="1.5"/>
          <path d="M160 56 L100 72 L100 112 L160 128 L220 112 L220 72 Z" fill="#7C3AED" opacity="0.15" stroke="#7C3AED" stroke-width="1.5"/>
          <rect x="28" y="232" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="48" height="12" rx="2" fill="#EC4899"/>
          <rect x="28" y="252" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="56" height="12" rx="2" fill="#0284C7"/>
          <rect x="28" y="272" width="80" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="60" height="12" rx="2" fill="#7C3AED"/>
          <rect x="140" y="232" width="144" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="140" y="232" width="72" height="8" rx="2" fill="#1E3A8A"/>
          <rect x="140" y="252" width="144" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="140" y="252" width="96" height="8" rx="2" fill="#0D9488"/>
          <rect x="140" y="272" width="144" height="8" rx="2" fill="#E2E8F0"/>
          <rect x="140" y="272" width="48" height="8" rx="2" fill="#F59E0B"/>
          <rect x="140" y="292" width="144" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'operations-efficiency': {
      category: 'Operations',
      name: 'Operations Efficiency',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="296" height="80" rx="8" fill="#F3F4F6" stroke="#D1D5DB" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="28" y="24" width="16" height="16" rx="3" fill="#1E3A8A"/>
          <rect x="52" y="24" width="100" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="28" y="48" width="16" height="16" rx="3" fill="#0D9488"/>
          <rect x="52" y="48" width="80" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="176" y="24" width="16" height="16" rx="3" fill="#F59E0B"/>
          <rect x="200" y="24" width="72" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="176" y="48" width="16" height="16" rx="3" fill="#DC2626"/>
          <rect x="200" y="48" width="64" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="28" y="120" width="256" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="28" y="120" width="180" height="16" rx="3" fill="#1E3A8A"/>
          <rect x="28" y="144" width="256" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="28" y="144" width="140" height="16" rx="3" fill="#0D9488"/>
          <rect x="28" y="168" width="256" height="16" rx="3" fill="#E2E8F0"/>
          <rect x="28" y="168" width="96" height="16" rx="3" fill="#F59E0B"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="72" height="12" rx="2" fill="#1E3A8A"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="56" height="12" rx="2" fill="#0D9488"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="256" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'product-performance': {
      category: 'Sales',
      name: 'Product Performance',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#EFF6FF" stroke="#BFDBFE" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#ECFDF5" stroke="#A7F3D0" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="28" y="120" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="120" width="200" height="12" rx="2" fill="#1E3A8A"/>
          <rect x="28" y="140" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="140" width="160" height="12" rx="2" fill="#0D9488"/>
          <rect x="28" y="160" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="160" width="120" height="12" rx="2" fill="#F59E0B"/>
          <rect x="28" y="180" width="256" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="180" width="80" height="12" rx="2" fill="#7C3AED"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="72" height="12" rx="2" fill="#1E3A8A"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="56" height="12" rx="2" fill="#0D9488"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="256" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    },
    'customer-retention': {
      category: 'Customers',
      name: 'Customer Retention',
      structureSvg: `
        <svg viewBox="0 0 320 350" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect x="12" y="12" width="144" height="80" rx="8" fill="#FEF3C7" stroke="#FDE68A" stroke-width="1"/>
          <rect x="164" y="12" width="144" height="80" rx="8" fill="#FCE7F3" stroke="#FBCFE8" stroke-width="1"/>
          <rect x="12" y="104" width="296" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="12" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="164" y="216" width="144" height="100" rx="8" fill="#F8FAFC" stroke="#E2E8F0" stroke-width="1"/>
          <rect x="36" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="36" y="120" width="8" height="52" rx="2" fill="#F59E0B"/>
          <rect x="52" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="52" y="120" width="8" height="48" rx="2" fill="#F59E0B"/>
          <rect x="68" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="68" y="120" width="8" height="44" rx="2" fill="#F59E0B"/>
          <rect x="84" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="84" y="120" width="8" height="40" rx="2" fill="#F59E0B"/>
          <rect x="100" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="100" y="120" width="8" height="36" rx="2" fill="#F59E0B"/>
          <rect x="116" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="116" y="120" width="8" height="32" rx="2" fill="#F59E0B"/>
          <rect x="132" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="132" y="120" width="8" height="28" rx="2" fill="#F59E0B"/>
          <rect x="148" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="148" y="120" width="8" height="24" rx="2" fill="#F59E0B"/>
          <rect x="164" y="120" width="8" height="60" rx="2" fill="#E2E8F0"/>
          <rect x="164" y="120" width="8" height="20" rx="2" fill="#F59E0B"/>
          <path d="M32 148 L288 130" stroke="#DC2626" stroke-width="2" stroke-dasharray="4 4" fill="none" stroke-linecap="round"/>
          <rect x="28" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="232" width="64" height="12" rx="2" fill="#F59E0B"/>
          <rect x="144" y="232" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="232" width="48" height="12" rx="2" fill="#DC2626"/>
          <rect x="260" y="232" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="252" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="252" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="144" y="272" width="100" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="260" y="272" width="40" height="12" rx="2" fill="#E2E8F0"/>
          <rect x="28" y="292" width="256" height="12" rx="2" fill="#E2E8F0"/>
        </svg>
      `
    }
  };

  function init() {
    selectedTemplate = getSelectedTemplate();
    renderProgressChecklist();
    renderPreview();
    updateConnectionStatus();
    setupEventListeners();
  }

  function getSelectedTemplate() {
    try {
      const stored = sessionStorage.getItem('qa_selected_template');
      if (stored && templatePreviews[stored]) {
        return stored;
      }
    } catch (e) {
      // sessionStorage not available
    }
    return 'sales-analytics';
  }

  function renderProgressChecklist() {
    if (!progressChecklist) return;

    progressChecklist.innerHTML = generationSteps.map((step, index) => `
      <div class="checklist-item checklist-item--pending" data-step="${step.id}" role="listitem" aria-label="Step ${index + 1}: ${step.label}">
        <div class="checklist-item__icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>
        </div>
        <span class="checklist-item__text">${step.label}</span>
      </div>
    `).join('');
  }

  function renderPreview() {
    const template = templatePreviews[selectedTemplate];
    if (!template) return;

    if (previewCategory) previewCategory.textContent = template.category;
    if (previewTemplateName) previewTemplateName.textContent = template.name;
    if (previewStructure) previewStructure.innerHTML = template.structureSvg;
  }

  function setupEventListeners() {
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

  // ---- Public API for future backend integration ----

  /**
   * Update the generation progress from real backend events
   * @param {Object} progress - Progress data from backend
   * @param {number} progress.currentStep - 1-based current step index
   * @param {number} progress.completedSteps - Number of completed steps
   * @param {number} progress.percentage - Overall progress percentage (0-100)
   * @param {string} progress.status - 'running' | 'completed' | 'error'
   * @param {string} [progress.error] - Error message if status is 'error'
   */
  function updateGenerationProgress(progress) {
    if (!progress || typeof progress !== 'object') return;

    // Show progress bar when generation starts
    if (progressBarContainer) {
      progressBarContainer.hidden = false;
    }

    // Hide backend notice when real generation is running
    if (backendNotice) {
      backendNotice.hidden = true;
    }

    // Update checklist items
    generationSteps.forEach((step, index) => {
      const item = progressChecklist?.querySelector(`[data-step="${step.id}"]`);
      if (!item) return;

      item.classList.remove('checklist-item--pending', 'checklist-item--active', 'checklist-item--complete');

      if (index < (progress.completedSteps || 0)) {
        item.classList.add('checklist-item--complete');
      } else if (index === (progress.currentStep - 1) && progress.status === 'running') {
        item.classList.add('checklist-item--active');
      } else {
        item.classList.add('checklist-item--pending');
      }
    });

    // Update progress bar
    const percentage = Math.max(0, Math.min(100, progress.percentage || 0));
    if (progressBarFill) {
      progressBarFill.style.width = `${percentage}%`;
      progressBarFill.setAttribute('aria-valuenow', percentage);
    }
    if (progressPercentage) {
      progressPercentage.textContent = `${Math.round(percentage)}%`;
    }

    // Update step indicator
    const currentStep = Math.max(1, Math.min(generationSteps.length, progress.currentStep || 1));
    if (progressStepIndicator) {
      progressStepIndicator.textContent = `Step ${currentStep} of ${generationSteps.length}`;
    }

    // Show completion
    if (progress.status === 'completed') {
      if (previewCompletion) {
        previewCompletion.hidden = false;
      }
      if (progressBarContainer) {
        progressBarContainer.hidden = true;
      }
    }

    // Show error
    if (progress.status === 'error' && progress.error) {
      if (backendNotice) {
        backendNotice.hidden = false;
        backendNotice.querySelector('.backend-notice__text').textContent = `Generation failed: ${progress.error}`;
      }
    }
  }

  /**
   * Reset the generation UI to initial state
   */
  function resetGenerationUI() {
    renderProgressChecklist();
    if (progressBarContainer) progressBarContainer.hidden = true;
    if (backendNotice) backendNotice.hidden = false;
    if (previewCompletion) previewCompletion.hidden = true;
    if (progressBarFill) progressBarFill.style.width = '0%';
    if (progressPercentage) progressPercentage.textContent = '0%';
    if (progressStepIndicator) progressStepIndicator.textContent = `Step 1 of ${generationSteps.length}`;
  }

  /**
   * Set the selected template (called when navigating from template chooser)
   * @param {string} templateId - Template ID from templatePreviews
   */
  function setSelectedTemplate(templateId) {
    if (templatePreviews[templateId]) {
      selectedTemplate = templateId;
      try {
        sessionStorage.setItem('qa_selected_template', templateId);
      } catch (e) {
        // ignore
      }
      renderPreview();
    }
  }

  /**
   * Get current selected template
   * @returns {string}
   */
  function getCurrentTemplate() {
    return selectedTemplate;
  }

  // Expose for future backend integration
  window.QueryAgentDashboardGenerating = {
    updateGenerationProgress,
    resetGenerationUI,
    setSelectedTemplate,
    getCurrentTemplate
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();