"""The real model client: Entra sign-in, the HTTP transport and the framework client.

Only `interfaces/composition.py` imports this package. Importing the framework or
`azure.identity` is slow, so each is imported where it is used.
"""
