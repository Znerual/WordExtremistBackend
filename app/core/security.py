# app/core/security.py
import logging
from datetime import datetime, timedelta, timezone
from jose import jwt, JWTError
from fastapi import HTTPException, status
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
import bcrypt

from app.core.config import settings

# A simple cache for Google's public keys to avoid fetching them on every request
# google-auth's id_token.verify_oauth2_token handles caching internally if you provide a requests.Request() object.
# For direct use with id_token.verify_token, you might manage a simpler cache or rely on library's internal.
# However, id_token.verify_oauth2_token is generally preferred as it handles more.
logger = logging.getLogger("app.core.security")  # Logger for this module
GOOGLE_REQUEST_SESSION = google_requests.Request() # Re-use a session for requests

def get_password_hash(password: str) -> str:
    """Hashes a password using bcrypt."""
    # Generate a salt and hash the password
    # bcrypt.gensalt() creates a new salt for each password, which is good practice.
    # The salt is embedded within the resulting hash string.
    password_bytes = password.encode('utf-8') # bcrypt works with bytes
    hashed_bytes = bcrypt.hashpw(password_bytes, bcrypt.gensalt())
    return hashed_bytes.decode('utf-8') # Store the hash as a string

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plain password against a stored bcrypt hash."""
    plain_password_bytes = plain_password.encode('utf-8')
    hashed_password_bytes = hashed_password.encode('utf-8')
   
    return bcrypt.checkpw(plain_password_bytes, hashed_password_bytes)
   

async def verify_google_id_token(token: str) -> dict:
    """
    Verifies a Google ID token.
    Returns the token payload if valid, otherwise raises HTTPException.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate Google credentials",
        headers={"WWW-Authenticate": "Bearer error=\"invalid_token\""},
    )
    try:
        # Verify the ID token while checking if the token was issued to your app's client ID.
        # This also checks expiration, signature, etc.
        idinfo = id_token.verify_oauth2_token(
            token, GOOGLE_REQUEST_SESSION, settings.GOOGLE_CLIENT_ID
        )

        # idinfo contains the decoded token claims:
        # idinfo['iss'] (issuer)
        # idinfo['sub'] (subject - Google User ID, this is what you store)
        # idinfo['aud'] (audience - should match your GOOGLE_CLIENT_ID)
        # idinfo['email']
        # idinfo['email_verified']
        # idinfo['name'] (display name)
        # idinfo['picture'] (profile picture URL)
        # idinfo['exp'] (expiration time)

        if idinfo['iss'] not in ['accounts.google.com', 'https://accounts.google.com']:
            logger.error(f"Invalid issuer in Google ID token: {idinfo['iss']}")
            raise ValueError('Wrong issuer.')

        # You can add more checks here if needed (e.g., specific hd domain for G Suite)

        return idinfo # This is the dictionary of claims

    except ValueError as e:
        # This error occurs if the token is invalid (e.g., wrong issuer, expired, bad signature, wrong audience)
        logger.exception(f"Google ID Token ValueError: {e}")
        raise credentials_exception
    except Exception as e:
        logger.exception(f"Unexpected error verifying Google ID Token: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error during Google token verification"
        )

def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    # Add 'iss' (issuer) and 'aud' (audience) for better token validation if desired
    # to_encode.update({"iss": "your_backend_name", "aud": "your_client_audience"})
    encoded_jwt = jwt.encode(to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM) # Use your actual key/algo from settings
    return encoded_jwt

async def verify_backend_token(token: str) -> dict:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate backend token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        # Use the jwt object to decode
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            # options={"verify_aud": False, "verify_iss": False} # If you don't set/check audience/issuer
        )
        # Example: Check for expiration, which decode() handles by default
        # You could add more checks here like 'iss' or 'aud' if you set them during creation.
        # if payload.get("iss") != "your_project_name_or_url":
        #     raise JWTError("Invalid issuer")
            
        return payload
    except JWTError as e: # Catches errors from jwt.decode (e.g., signature expired, invalid signature)
        logger.exception(f"JWTError during backend token verification: {e}")
        raise credentials_exception
    except Exception as e: # Catch any other unexpected errors
        logger.exception(f"Unexpected error verifying backend token: {e}")
        raise credentials_exception