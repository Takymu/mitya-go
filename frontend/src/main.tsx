import React from 'react'
import ReactDOM from 'react-dom/client'

import '@fontsource/ibm-plex-sans/400.css'
import '@fontsource/ibm-plex-sans/500.css'
import '@fontsource/ibm-plex-sans/600.css'

import './theme/tokens.css'
import './styles.css'
import './components/common.css'
import App from './App'
import { I18nProvider } from './i18n/I18nProvider'
import { pageFromSearch } from './shell/useEditorUrl'
import { currentUrlState } from './state/useUrlState'
import { useCorners, useTheme } from './theme/theme'

function Root() {
  useTheme()
  useCorners()
  const Page = pageFromSearch(window.location.search)
  if (Page === null) {
    return <App />
  }

  return (
    <I18nProvider>
      <Page url={currentUrlState()} />
    </I18nProvider>
  )
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
)
