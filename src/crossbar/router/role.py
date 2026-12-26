#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import re
from collections.abc import Mapping
from pprint import pformat
from typing import Dict, List, NamedTuple, Optional, Set, Tuple

from autobahn.util import hltype, hlval
from autobahn.wamp.exception import ApplicationError
from autobahn.wamp.uri import convert_starred_uri
from pytrie import StringTrie
from twisted.python.failure import Failure
from txaio import make_logger

__all__ = ("RouterRole", "RouterTrustedRole", "RouterRoleStaticAuth", "RouterRoleDynamicAuth", "RouterRoleLMDBAuth")


class RouterPermissions(object):
    __slots__ = (
        "uri",
        "match",
        "call",
        "register",
        "publish",
        "subscribe",
        "disclose_caller",
        "disclose_publisher",
        "cache",
        "validate",
    )

    def __init__(
        self,
        uri,
        match,
        call=False,
        register=False,
        publish=False,
        subscribe=False,
        disclose_caller=False,
        disclose_publisher=False,
        cache=True,
        validate=None,
    ):
        """

        :param uri: The URI to match.
        """
        assert uri is None or isinstance(uri, str)
        assert match is None or match in ["exact", "prefix", "wildcard"]
        assert isinstance(call, bool)
        assert isinstance(register, bool)
        assert isinstance(publish, bool)
        assert isinstance(subscribe, bool)
        assert isinstance(disclose_caller, bool)
        assert isinstance(disclose_publisher, bool)
        assert isinstance(cache, bool)
        assert validate is None or isinstance(validate, dict)

        self.uri = uri
        self.match = match
        self.call = call
        self.register = register
        self.publish = publish
        self.subscribe = subscribe
        self.disclose_caller = disclose_caller
        self.disclose_publisher = disclose_publisher
        self.cache = cache
        self.validate = validate

    def __repr__(self):
        return 'RouterPermissions(uri="{}", match="{}", call={}, register={}, publish={}, subscribe={}, disclose_caller={}, disclose_publisher={}, cache={}, validate={})'.format(
            self.uri,
            self.match,
            self.call,
            self.register,
            self.publish,
            self.subscribe,
            self.disclose_caller,
            self.disclose_publisher,
            self.cache,
            self.validate,
        )

    def to_dict(self):
        return {
            "uri": self.uri,
            "match": self.match,
            "allow": {
                "call": self.call,
                "register": self.register,
                "publish": self.publish,
                "subscribe": self.subscribe,
            },
            "disclose": {"caller": self.disclose_caller, "publisher": self.disclose_publisher},
            "validate": self.validate,
            "cache": self.cache,
        }

    @staticmethod
    def from_dict(obj):
        assert isinstance(obj, dict)

        uri = obj.get("uri", None)

        # support "starred" URIs:
        if "match" in obj:
            # when a match policy is explicitly configured, the starred URI
            # conversion logic is skipped! we want to preserve the higher
            # expressiveness of regular WAMP URIs plus explicit match policy
            match = obj["match"]
        else:
            # when no explicit match policy is selected, we assume the use
            # of starred URIs and convert to regular URI + detected match policy
            uri, match = convert_starred_uri(uri)

        allow = obj.get("allow", {})
        assert isinstance(allow, dict)
        allow_call = allow.get("call", False)
        allow_register = allow.get("register", False)
        allow_publish = allow.get("publish", False)
        allow_subscribe = allow.get("subscribe", False)

        disclose = obj.get("disclose", {})
        assert isinstance(disclose, dict)
        disclose_caller = disclose.get("caller", False)
        disclose_publisher = disclose.get("publisher", False)

        cache = obj.get("cache", False)

        validate = obj.get("validate", None)
        if validate:
            for k in validate:
                if k not in [
                    "extra",
                    "event",
                    "call",
                    "call_progress",
                    "event_result",
                    "call_result",
                    "call_result_progress",
                    "call_error",
                ]:
                    raise RuntimeError('invalid key "{}" in role-permissions configuration'.format(k))
                if (k == "extra" and not isinstance(validate[k], Mapping)) or (
                    k != "extra" and not isinstance(validate[k], str)
                ):
                    print(type(k), type(validate[k]), k, validate[k])
                    raise RuntimeError(
                        'invalid value type "{}" for key "{}" in role-permissions configuration'.format(
                            type(validate[k]), k
                        )
                    )

        return RouterPermissions(
            uri,
            match,
            call=allow_call,
            register=allow_register,
            publish=allow_publish,
            subscribe=allow_subscribe,
            disclose_caller=disclose_caller,
            disclose_publisher=disclose_publisher,
            cache=cache,
            validate=validate,
        )


class RouterRole(object):
    """
    Base class for router roles.
    """

    log = make_logger()

    def __init__(self, router, uri, allow_by_default=False):
        """
        Ctor.

        :param uri: The URI of the role.
        :type uri: str
        """
        self.router = router
        self.uri = uri
        self.allow_by_default = allow_by_default

    def authorize(self, session, uri, action, options):
        """
        Authorize a session connected under this role to perform the given
        action on the given URI.

        :param session: The WAMP session that requests the action.
        :type session: Instance of :class:`autobahn.wamp.protocol.ApplicationSession`
        :param uri: The URI on which to perform the action.
        :type uri: str
        :param action: The action to be performed.
        :type action: str

        :return: bool -- Flag indicating whether session is authorized or not.
        """
        self.log.debug("CrossbarRouterRole.authorize {uri} {action}", uri=uri, action=action)
        return self.allow_by_default


class RouterTrustedRole(RouterRole):
    """
    A router role that is trusted to do anything. This is used e.g. for the
    service session run internally run by a router.
    """

    def authorize(self, session, uri, action, options):
        self.log.debug(
            "CrossbarRouterTrustedRole.authorize {myuri} {uri} {action} {options}",
            myuri=self.uri,
            uri=uri,
            action=action,
            options=options,
        )
        return True


def _compile_wildcard(uri: str) -> re.Pattern[str]:
    """
    Compile a wildcard URI pattern, like ``com..private``: an empty component matches exactly one
    non-empty component, all others are compared literally.
    """
    return re.compile(r"\.".join(re.escape(component) or r"[^\s\.#]+" for component in uri.split(".")))


class _UriSet(NamedTuple):
    """
    The set of URIs a rule, a subscription or a registration applies to.

    With ``components`` set, these are the URIs with exactly that many components. Each entry is the
    text and whether the component may continue after this text: ``("com", False)`` is the component
    ``com``, ``("", True)`` any component. Otherwise these are all URIs starting with ``prefix``.
    """

    prefix: str
    components: Optional[Tuple[Tuple[str, bool], ...]] = None

    @staticmethod
    def from_pattern(uri: str, match: Optional[str]) -> "_UriSet":
        if match == "prefix":
            return _UriSet(uri)
        components = tuple((text, match == "wildcard" and not text) for text in uri.split("."))
        return _UriSet._from_components(components)

    @staticmethod
    def _from_components(components: Tuple[Tuple[str, bool], ...]) -> "_UriSet":
        # the text all URIs of the set start with
        fixed: List[str] = []
        for text, is_open in components:
            fixed.append(text)
            if is_open:
                break
        return _UriSet(".".join(fixed), components)

    def intersection(self, other: "_UriSet") -> Optional["_UriSet"]:
        """
        The URIs which are in both sets, or None if there are none.
        """
        if self.components is None and other.components is None:
            if self.prefix.startswith(other.prefix):
                return self
            return other if other.prefix.startswith(self.prefix) else None

        if self.components is None:
            return other.intersection(self)

        other_components = other.components
        if other_components is None:
            texts = other.prefix.split(".")
            missing = len(self.components) - len(texts)
            if missing < 0:
                return None
            other_components = (
                tuple((text, False) for text in texts[:-1]) + ((texts[-1], True),) + (("", True),) * missing
            )

        if len(self.components) != len(other_components):
            return None

        result = []
        for (text1, is_open1), (text2, is_open2) in zip(self.components, other_components):
            if text1 == text2:
                result.append((text1, is_open1 and is_open2))
            elif is_open2 and text1.startswith(text2):
                result.append((text1, is_open1))
            elif is_open1 and text2.startswith(text1):
                result.append((text2, is_open2))
            else:
                return None
        return _UriSet._from_components(tuple(result))

    def contains(self, other: "_UriSet") -> bool:
        """
        Whether all URIs of the other set are in this set.
        """
        if self.components is None:
            return other.prefix.startswith(self.prefix)
        return self.intersection(other) == other


class RouterRoleStaticAuth(RouterRole):
    """
    A role on a router realm that is authorized using a static configuration.
    """

    def __init__(self, router, uri, permissions=None, default_permissions=None):
        """

        :param router: The router this role is defined on.
        :type router: obj
        :param uri: The URI of the role.
        :type uri: unicode
        :param permissions: A permissions configuration, e.g. a list
           of permission dicts like `{'uri': 'com.example.*', 'call': True}`
        :type permissions: list of dict
        :param default_permissions: The default permissions to apply when no other
            configured permission matches. The default permissions when not explicitly
            set is to deny all actions on all URIs!
        :type default_permissions: dict
        """
        RouterRole.__init__(self, router, uri)
        assert permissions is None or isinstance(permissions, list)
        if permissions:
            for p in permissions:
                assert isinstance(p, dict)
        assert default_permissions is None or isinstance(default_permissions, dict)

        # default permissions (used when nothing else is matching)
        # note: default permissions have their matching URI and match policy set to None!
        if default_permissions:
            self._default = RouterPermissions.from_dict(default_permissions)
        else:
            self._default = RouterPermissions(
                None,
                None,
                call=False,
                register=False,
                publish=False,
                subscribe=False,
                disclose_caller=False,
                disclose_publisher=False,
                cache=True,
            )

        # Explicitly configured permissions, one collection per match policy, so that a rule can
        # not hide a rule of another policy (GHSA-8656-j22x-xh28). If the same URI is configured
        # twice with the same policy, the last rule is used.
        exact: Dict[str, RouterPermissions] = {}
        wildcard: Dict[str, RouterPermissions] = {}
        prefix = StringTrie()

        for obj in permissions or []:
            perms = RouterPermissions.from_dict(obj)
            if ".." in perms.uri or (perms.match == "wildcard" and "" in perms.uri.split(".")):
                wildcard[perms.uri] = perms
            elif perms.match == "prefix":
                prefix[perms.uri] = perms
            else:
                exact[perms.uri] = perms

        self._exact_permissions = exact
        self._prefix_permissions = prefix

        # The most specific wildcard rule comes first: compare from the left, a fixed component
        # goes before a wildcard. Two different patterns of the same length are never equal in
        # this order if both match the same URI, so the order of the configuration is irrelevant.
        self._wildcard_permissions = [
            (_compile_wildcard(perms.uri), perms)
            for perms in sorted(
                wildcard.values(), key=lambda perms: [component == "" for component in perms.uri.split(".")]
            )
        ]

        # all rules with the URIs they apply to, the one that wins comes first
        self._rules: List[Tuple[_UriSet, RouterPermissions]] = (
            [(_UriSet.from_pattern(perms.uri, "exact"), perms) for perms in exact.values()]
            + [(_UriSet.from_pattern(perms.uri, "wildcard"), perms) for _, perms in self._wildcard_permissions]
            + [
                (_UriSet.from_pattern(perms.uri, "prefix"), perms)
                for perms in sorted(prefix.values(), key=lambda perms: len(perms.uri), reverse=True)
            ]
            + [(_UriSet.from_pattern("", "prefix"), self._default)]
        )

        # rules for which it was logged that they do not allow a pattern
        self._logged_rules: Set[int] = set()

    def _find_pattern_permissions(self, uri: str, match: str, action: str) -> Optional[RouterPermissions]:
        """
        Find the rule for a pattern-based subscription or registration.

        A pattern is only allowed if the action is allowed for every URI the pattern matches. This is
        the case if each rule which denies the action for some of these URIs is overruled there by a
        more specific rule which allows it. In rare cases this takes several rules together: the
        pattern is not allowed then.

        :return: The first rule that applies to all URIs of the pattern, or None if not allowed.
        """
        requested = _UriSet.from_pattern(uri, match)
        allowing: List[_UriSet] = []

        for uris, permissions in self._rules:
            affected = uris.intersection(requested)
            if affected is None:
                continue
            if getattr(permissions, action):
                allowing.append(uris)
            elif not any(rule.contains(affected) for rule in allowing):
                if id(permissions) not in self._logged_rules:
                    self._logged_rules.add(id(permissions))
                    self.log.warn(
                        'role "{role}": {action} for pattern "{uri}" (match="{match}") denied, as the pattern includes '
                        "URIs for which {rule} does not allow it (logged once per rule)",
                        role=self.uri,
                        action=action,
                        uri=uri,
                        match=match,
                        rule="the default"
                        if permissions is self._default
                        else 'the rule "{}" (match="{}")'.format(permissions.uri, permissions.match),
                    )
                return None
            if uris.contains(requested):
                return permissions

        return None

    def _find_permissions(self, uri: str) -> RouterPermissions:
        """
        Find the rule for the given URI: an exact rule wins over a wildcard rule, a wildcard rule
        over a prefix rule. Of several wildcard rules the most specific one wins, and of several
        prefix rules the longest one.
        """
        permissions = self._exact_permissions.get(uri)
        if permissions is not None:
            return permissions

        for pattern, permissions in self._wildcard_permissions:
            if pattern.fullmatch(uri):
                return permissions

        try:
            return self._prefix_permissions.longest_prefix_value(uri)
        except KeyError:
            # workaround because of https://bitbucket.org/gsakkis/pytrie/issues/4/string-keys-of-zero-length-are-not
            return self._prefix_permissions.get("", self._default)

    def authorize(self, session, uri, action, options):
        """
        Authorize a session connected under this role to perform the given
        action on the given URI.

        :param session: The WAMP session that requests the action.
        :type session: Instance of :class:`autobahn.wamp.protocol.ApplicationSession`
        :param uri: The URI on which to perform the action.
        :type uri: str
        :param action: The action to be performed.
        :type action: str
        :param options: The options of the request. For a pattern-based subscription or registration,
            ``match`` is the matching policy, and the action must be allowed for all matching URIs.
        :type options: dict

        :return: bool -- Flag indicating whether session is authorized or not.
        """
        match = options.get("match") if options else None
        if match in ("prefix", "wildcard") and action in ("subscribe", "register"):
            pattern_permissions = self._find_pattern_permissions(uri, match, action)
            if pattern_permissions is None:
                return {"allow": False, "cache": False}
            permissions = pattern_permissions
        else:
            permissions = self._find_permissions(uri)

        # we now have some permissions, either from matching something
        # or via self._default

        if action == "publish":
            authorization = {
                "allow": permissions.publish,
                "disclose": permissions.disclose_publisher,
                "cache": permissions.cache,
            }

        elif action == "subscribe":
            authorization = {"allow": permissions.subscribe, "cache": permissions.cache}

        elif action == "call":
            authorization = {
                "allow": permissions.call,
                "disclose": permissions.disclose_caller,
                "cache": permissions.cache,
            }

        elif action == "register":
            authorization = {"allow": permissions.register, "cache": permissions.cache}

        else:
            # should not arrive here
            raise Exception("logic error")

        # if the action is allowed, add any application payload validation configuration
        if authorization["allow"]:
            authorization["validate"] = permissions.validate

        self.log.debug(
            '{func} uri="{uri}", action="{action}", options={options} => authorization=\n{authorization}',
            func=hltype(self.authorize),
            uri=hlval(uri),
            action=hlval(action),
            options=options,
            authorization=pformat(authorization),
        )

        return authorization


class TooManyPendingAuthorizations(ApplicationError):
    """
    A session has too many requests waiting for the dynamic authorizer.
    """

    def __init__(self, limit):
        ApplicationError.__init__(
            self,
            ApplicationError.AUTHORIZATION_FAILED,
            "too many requests of this session are waiting for authorization (limit is {})".format(limit),
        )


class RouterRoleDynamicAuth(RouterRole):
    """
    A role on a router realm that is authorized by calling (via WAMP RPC)
    an authorizer function provided by the app.
    """

    # default for how many requests of one session can wait for the authorizer
    MAX_PENDING_AUTHORIZATIONS = 100

    def __init__(self, router, uri, authorizer, max_pending=MAX_PENDING_AUTHORIZATIONS):
        """

        :param router: The router to which to add the role
        :type router: instance of ``crossbar.router.router.Router``
        :param id: The URI of the role.
        :type id: unicode
        :param authorizer: The dynamic authorizer configuration.
        :type authorizer: dict
        :param max_pending: How many requests of one session can wait for the authorizer.
        :type max_pending: int
        """
        RouterRole.__init__(self, router, uri)
        self._max_pending = max_pending

        # number of requests waiting for the authorizer, by session
        self._pending = {}

        # the URI (identifying name) of the authorizer
        self._uri = uri

        # the dynamic authorizer configuration
        # {
        #     "name": "app",
        #     "authorizer": "com.example.auth"
        # }
        self._authorizer = authorizer

        # the session from which to call the dynamic authorizer: this is
        # the default service session on the realm
        self._session = router._realm.session

    def authorize(self, session, uri, action, options):
        """
        Authorize a session connected under this role to perform the given
        action on the given URI.

        :param session: The WAMP session that requests the action.
        :type session: Instance of :class:`autobahn.wamp.protocol.ApplicationSession`
        :param uri: The URI on which to perform the action.
        :type uri: str
        :param action: The action to be performed.
        :type action: str
        :param options:
        :type options:

        :return: bool -- Flag indicating whether session is authorized or not.
        """
        pending = self._pending.get(session, 0)
        if pending >= self._max_pending:
            raise TooManyPendingAuthorizations(self._max_pending)

        session_details = getattr(session, "_session_details", None)
        if session_details is None:
            # this happens for "embedded" sessions -- perhaps we
            # should have a better way to detect this -- also
            # session._transport should be a RouterApplicationSession
            details = {
                "session": session._session_id,
                "authid": session._authid,
                "authrole": session._authrole,
                "authmethod": session._authmethod,
                "authprovider": session._authprovider,
                "authextra": session._authextra,
                "transport": {
                    "type": "stdio",  # or maybe "embedded"?
                },
            }
        else:
            _td = session._transport.transport_details.marshal() if session._transport.transport_details else None
            details = {
                "session": session_details.session,
                "authid": session_details.authid,
                "authrole": session_details.authrole,
                "authmethod": session_details.authmethod,
                "authprovider": session_details.authprovider,
                "authextra": session_details.authextra,
                "transport": _td,
            }

        self.log.debug(
            "CrossbarRouterRoleDynamicAuth.authorize {uri} {action} {details}", uri=uri, action=action, details=details
        )

        d = self._session.call(self._authorizer, details, uri, action, options)

        self._pending[session] = pending + 1
        if pending + 1 == self._max_pending:
            self.log.warn(
                "session {session_id} has {pending} requests waiting for authorizer {authorizer}: more are rejected",
                session_id=session._session_id,
                pending=pending + 1,
                authorizer=self._authorizer,
            )

        # we could do backwards-compatibility for clients that didn't
        # yet add the 5th "options" argument to their authorizers like
        # so:
        def maybe_call_old_way(result):
            if isinstance(result, Failure):
                if isinstance(result.value, ApplicationError):
                    if "takes exactly 4 arguments" in str(result.value):
                        self.log.warn(
                            "legacy authorizer '{auth}'; should take 5 arguments. Calling with 4.",
                            auth=self._authorizer,
                        )
                        return self._session.call(self._authorizer, session_details, uri, action)
            return result

        d.addBoth(maybe_call_old_way)

        def sanity_check(authorization):
            """
            Ensure the return-value we got from the user-supplied method makes sense
            """
            if isinstance(authorization, dict):
                # check keys
                for key in authorization.keys():
                    if key not in ["allow", "cache", "disclose", "validate"]:
                        return Failure(
                            ValueError(
                                "Authorizer returned unknown key '{key}'".format(
                                    key=key,
                                )
                            )
                        )
                # must have "allow" key
                if "allow" not in authorization:
                    return Failure(ValueError("Authorizer must have 'allow' in returned dict"))
                # check bool-valued keys
                for key in ["allow", "cache", "disclose"]:
                    if key in authorization:
                        value = authorization[key]
                        if not isinstance(value, bool):
                            return Failure(ValueError("Authorizer must have bool for '{}'".format(key)))
                # check dict-valued keys
                for key in ["validate"]:
                    if key in authorization:
                        value = authorization[key]
                        if value is not None and not isinstance(value, Mapping):
                            return Failure(
                                ValueError("Authorizer must have dict for '{}' (if present and not null)".format(key))
                            )
                return authorization

            elif isinstance(authorization, bool):
                return authorization

            return Failure(
                ValueError(
                    "Authorizer returned unknown type '{name}'".format(
                        name=type(authorization).__name__,
                    )
                )
            )

        d.addCallback(sanity_check)

        def done(result):
            self._pending[session] -= 1
            if not self._pending[session]:
                del self._pending[session]
            return result

        d.addBoth(done)
        return d


class RouterRoleLMDBAuth(RouterRole):
    """
    A role on a router realm that is authorized from a node LMDB embedded database.
    """

    def __init__(self, router, uri, store):
        """

        :param uri: The URI of the role.
        :type uri: unicode
        """
        RouterRole.__init__(self, router, uri)
        self._store = store

    def authorize(self, session, uri, action, options):
        """
        Authorize a session connected under this role to perform the given
        action on the given URI.

        :param session: The WAMP session that requests the action.
        :type session: Instance of :class:`autobahn.wamp.protocol.ApplicationSession`
        :param uri: The URI on which to perform the action.
        :type uri: unicode
        :param action: The action to be performed.
        :type action: unicode

        :returns: The authorization
        :rtype: dict
        """
        # FIXME: for the realm the router (self._router) is working for,
        # and for the role URI on that realm, lookup the authorization
        # in the respective node LMDB embedded database. returning a
        # Deferred that fires when the data was loaded from the database.
        # we expect being able to do millions of lookups per second, so this
        # should not be a bottleneck.
        raise Exception("not implemented yet")
