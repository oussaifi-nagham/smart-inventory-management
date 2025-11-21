import { bootstrapApplication } from '@angular/platform-browser';
import { appConfig } from './app/app.config';
import { AppComponent } from './app/app.component';
import { provideHttpClient } from '@angular/common/http';

bootstrapApplication(AppComponent, {
  ...appConfig, // Ensure appConfig is correct
  providers: [...(appConfig.providers || []), provideHttpClient()] // Merge correctly
}).catch((err) => console.error(err));