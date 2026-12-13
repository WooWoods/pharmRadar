import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from './en.json';
import { getStoredLocale } from './localeContext';
import zh from './zh.json';

void i18n.use(initReactI18next).init({
  resources: {
    zh: { translation: zh },
    en: { translation: en },
  },
  lng: getStoredLocale(),
  fallbackLng: 'zh',
  interpolation: {
    escapeValue: false,
  },
});

export default i18n;
