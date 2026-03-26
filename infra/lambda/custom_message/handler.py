"""
Cognito CustomMessage Lambda trigger.

Replaces default plain-text Cognito emails with branded HTML templates
for email verification and password reset flows.
"""

EMAIL_VERIFICATION_TEMPLATE = """\
<table cellpadding="0" cellspacing="0" width="100%" bgcolor="#f6f9fc" style="padding: 20px 0; font-family: Arial, sans-serif;">
  <tr>
    <td>
      <table align="center" cellpadding="0" cellspacing="0" width="600" bgcolor="#ffffff" style="border: 1px solid #dddddd; border-radius: 8px; overflow: hidden;">

        <tr>
          <td align="center" bgcolor="#0a646e" style="padding: 40px 20px;">
            <img src="https://devme.ai/wp-content/uploads/2026/01/dechiper-logo-white-01.png" alt="Decipher logo" style="max-width: 180px; height: auto; display: block;">
          </td>
        </tr>

        <tr>
          <td style="padding: 40px 30px 10px 30px; color: #333333; font-size: 22px; font-weight: bold; text-align: center;">
            Verify Your Email
          </td>
        </tr>

        <tr>
          <td style="padding: 10px 30px 20px 30px; color: #555555; font-size: 16px; line-height: 24px; text-align: center;">
            Hi,<br>
            Please use the following verification code to complete your action on <strong>Decipher</strong>.
          </td>
        </tr>

        <tr>
          <td align="center" style="padding: 20px 30px;">
            <div style="background-color: #f0f7ff; border: 2px dashed #0a646e; color: #0a646e; font-size: 32px; font-weight: bold; letter-spacing: 5px; padding: 15px 30px; display: inline-block; border-radius: 4px;">
              {####}
            </div>
          </td>
        </tr>

        <tr>
          <td style="padding: 20px 30px; color: #777777; font-size: 14px; line-height: 20px; text-align: center;">
            This code will expire shortly. If you did not request this code, please ignore this email.
          </td>
        </tr>

        <tr>
          <td style="padding: 30px 30px 20px 30px; border-top: 1px solid #eeeeee; text-align: center;">
            <span style="color: #555555; font-size: 15px; line-height: 24px;">
              <strong>Need help?</strong> Contact us at<br>
              <a href="mailto:support@devme.ai" style="color: #0a646e; text-decoration: none;">support@devme.ai</a>
            </span>
          </td>
        </tr>

        <tr>
          <td style="padding: 0 30px 30px 30px; color: #999999; font-size: 12px; text-align: center;">
            &copy; 2026 The I4DI Team. Sent to you via Decipher.
          </td>
        </tr>

      </table>
    </td>
  </tr>
</table>"""

PASSWORD_RESET_TEMPLATE = """\
<table cellpadding="0" cellspacing="0" width="100%" bgcolor="#f6f9fc" style="padding: 20px 0; font-family: Arial, sans-serif;">
  <tr>
    <td>
      <table align="center" cellpadding="0" cellspacing="0" width="600" bgcolor="#ffffff" style="border: 1px solid #dddddd; border-radius: 8px; overflow: hidden;">

        <tr>
          <td align="center" bgcolor="#0a646e" style="padding: 40px 20px;">
            <img src="https://devme.ai/wp-content/uploads/2026/01/dechiper-logo-white-01.png" alt="Decipher logo" style="max-width: 180px; height: auto; display: block;">
          </td>
        </tr>

        <tr>
          <td style="padding: 40px 30px 10px 30px; color: #333333; font-size: 22px; font-weight: bold; text-align: center;">
            Reset Your Password
          </td>
        </tr>

        <tr>
          <td style="padding: 10px 30px 20px 30px; color: #555555; font-size: 16px; line-height: 24px; text-align: center;">
            Hi,<br>
            We received a request to reset your password for your <strong>Decipher</strong> account. Please use the following code to proceed.
          </td>
        </tr>

        <tr>
          <td align="center" style="padding: 20px 30px;">
            <div style="background-color: #f0f7ff; border: 2px dashed #0a646e; color: #0a646e; font-size: 32px; font-weight: bold; letter-spacing: 5px; padding: 15px 30px; display: inline-block; border-radius: 4px;">
              {####}
            </div>
          </td>
        </tr>

        <tr>
          <td style="padding: 20px 30px; color: #777777; font-size: 14px; line-height: 20px; text-align: center;">
            If you did not request a password reset, you can safely ignore this email. This code will expire shortly.
          </td>
        </tr>

        <tr>
          <td style="padding: 30px 30px 20px 30px; border-top: 1px solid #eeeeee; text-align: center;">
            <span style="color: #555555; font-size: 15px; line-height: 24px;">
              <strong>Need help?</strong> Contact us at<br>
              <a href="mailto:support@devme.ai" style="color: #0a646e; text-decoration: none;">support@devme.ai</a>
            </span>
          </td>
        </tr>

        <tr>
          <td style="padding: 0 30px 30px 30px; color: #999999; font-size: 12px; text-align: center;">
            &copy; 2026 The I4DI Team. Sent to you via Decipher.
          </td>
        </tr>

      </table>
    </td>
  </tr>
</table>"""


def handler(event, context):
    trigger_source = event.get("triggerSource", "")

    if trigger_source in ("CustomMessage_SignUp", "CustomMessage_ResendCode"):
        event["response"]["emailSubject"] = "Verify Your Email - Decipher"
        event["response"]["emailMessage"] = EMAIL_VERIFICATION_TEMPLATE

    elif trigger_source == "CustomMessage_ForgotPassword":
        event["response"]["emailSubject"] = "Reset Your Password - Decipher"
        event["response"]["emailMessage"] = PASSWORD_RESET_TEMPLATE

    return event
