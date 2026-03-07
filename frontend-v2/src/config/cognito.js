const CLOUDFRONT_URL = 'https://d1hwm54siqkb6u.cloudfront.net';

const cognitoConfig = {
  userPoolId: import.meta.env.VITE_COGNITO_USER_POOL_ID || 'eu-north-1_ke6PRRqAv',
  userPoolClientId: import.meta.env.VITE_COGNITO_CLIENT_ID || '719teq1lf9015behmc0gr06nms',
  region: import.meta.env.VITE_AWS_REGION || 'eu-north-1',

  oauth: {
    domain: import.meta.env.VITE_COGNITO_DOMAIN || 'eu-north-1ke6prrqav.auth.eu-north-1.amazoncognito.com',
    scope: ['email', 'profile', 'openid'],
    redirectSignIn: import.meta.env.VITE_OAUTH_REDIRECT_SIGN_IN || CLOUDFRONT_URL,
    redirectSignOut: import.meta.env.VITE_OAUTH_REDIRECT_SIGN_OUT || CLOUDFRONT_URL,
    responseType: 'code',
  },

  identityPoolId: import.meta.env.VITE_COGNITO_IDENTITY_POOL_ID || '',
  googleClientId: import.meta.env.VITE_GOOGLE_CLIENT_ID || '',
};

export const amplifyConfig = {
  Auth: {
    Cognito: {
      userPoolId: cognitoConfig.userPoolId,
      userPoolClientId: cognitoConfig.userPoolClientId,
      signUpVerificationMethod: 'code',
      loginWith: {
        oauth: cognitoConfig.oauth.domain ? {
          domain: cognitoConfig.oauth.domain,
          scopes: cognitoConfig.oauth.scope,
          redirectSignIn: [cognitoConfig.oauth.redirectSignIn],
          redirectSignOut: [cognitoConfig.oauth.redirectSignOut],
          responseType: cognitoConfig.oauth.responseType,
          providers: ['Google'],
        } : undefined,
        email: true,
      },
    },
  },
};

export default cognitoConfig;
